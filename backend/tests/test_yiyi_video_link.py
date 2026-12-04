"""视频通知纯文字网址，所有发送均为内存Fake，不真实通知。"""
import copy
import hashlib
import json
from pathlib import Path

import pytest
from sqlalchemy import select, func
from app import models as m
from app.errors import DomainError
from app.yiyi_content import video_link_document, notification_text, content_fingerprint
from app.yiyi_fixed import ConfiguredYiyi
from conftest import publish
from test_yiyi_configured import preview, confirm
from test_yiyi_publication import Upstream, actions

API='/api/fire/admin/v1'
VIDEO_URL='https://media.wygzc.cn/com/fire/video/demo.mp4?sign=test-value&part=1'


class VideoUpstream(Upstream):
    credential_fingerprint='isolated-video-credential'
    def __init__(self):
        super().__init__()
        self.writes=[]
        self.send_bodies=[]
    def save_draft(self, content_id, **value):
        value=copy.deepcopy(value)
        self.writes.append(value)
        result=super().save_draft(content_id,**value)
        self.remote['draft']['bodyHtml']=self.remote['draft']['bodyHtml'].replace('https://media.example.invalid/com/fire/one.png',VIDEO_URL.replace('&','&amp;'))
        return result
    def send(self,*args,**kwargs):
        self.send_bodies.append(self.remote['published']['bodyHtml'])
        return super().send(*args,**kwargs)


@pytest.fixture
def video(app,client):
    app.state.test_identity.permissions.add('fire.content.send')
    raw=(Path(__file__).parent/'fixtures/video-h264.mp4').read_bytes()
    response=client.post(API+'/article-videos',files={'file':('demo.mp4',raw,'video/mp4')})
    assert response.status_code==200,response.text
    media=response.json()['data']
    source='<p>请观看演示。</p><video controls src="/api/fire/media/'+media['id']+'"></video>'
    created=client.post(API+'/articles',json={'title':'视频网址通知','content':source}).json()['data']
    formal=publish(client,created).json()['data']
    channel=VideoUpstream()
    app.state.providers.manual_yiyi=ConfiguredYiyi(channel,'org-a',[])
    return formal,channel,source


def test_link_document_is_one_plain_text_message_without_video_or_card():
    source='<p>正文</p><video src="data:video/mp4;base64,QQ=="></video>'
    result=video_link_document('标题',source,VIDEO_URL)
    assert result['deliveryFormat']=='video_link' and result['messageCount']==1 and result['attachmentType'] is None
    assert VIDEO_URL in result['notificationText'] and '视频链接（点击观看）' in result['notificationText']
    assert all(tag not in result['bodyHtml'] for tag in ['<video','<source','<img','<a '])
    assert notification_text(result['title'],result['bodyHtml'])==result['notificationText']


@pytest.mark.parametrize('url',['http://media.test/a.mp4','data:video/mp4;base64,QQ==','javascript:alert(1)',
    'https://user:password@media.test/a.mp4','https://media.test/a.mp4\ntext','https://media.test:99999/a.mp4','https://evil.test/com/fire/video/a.mp4','https://media.wygzc.cn/not-fire/a.mp4',None])
def test_invalid_or_credential_bearing_video_links_are_rejected(url):
    with pytest.raises(DomainError) as failure:
        video_link_document('题','<video src="data:video/mp4;base64,QQ=="></video>',url)
    assert failure.value.key=='yiyi_video_link_invalid'


def test_link_counts_toward_1000_code_point_limit():
    source='<p>正文</p><video src="x"></video>'
    with pytest.raises(DomainError) as failure:
        video_link_document('题',source,'https://media.wygzc.cn/com/fire/video/demo.mp4?sign='+'a'*1000)
    assert failure.value.key=='yiyi_video_link_too_long'


def test_video_layout_fingerprint_changes_but_image_layout_stays_compatible():
    body='<p>正文</p><video src="x"></video>'
    old={'title':'题','summary':'','bodyHtml':body,'deliveryLayout':'two-messages-normalized-text-v2','coverUrl':'','linkUrl':'','images':[]}
    old_hash=hashlib.sha256(json.dumps(old,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    assert content_fingerprint('题','',body)!=old_hash
    old['bodyHtml']='<p>正文</p><img src="x">'
    old_hash=hashlib.sha256(json.dumps(old,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    assert content_fingerprint('题','',old['bodyHtml'])==old_hash


def test_video_preview_uploads_once_publishes_plain_url_and_preserves_source(app,client,video):
    formal,channel,source=video
    response=preview(client,formal)
    assert response.status_code==200,response.text
    value=response.json()['data']
    assert value['deliveryFormat']=='video_link' and value['attachmentType'] is None and value['messageCount']==1
    assert value['textCodePoints']==len(value['notificationText']) and VIDEO_URL in value['notificationText']
    assert len(channel.writes)==2 and 'data:video/mp4;base64,' in channel.writes[0]['body_html']
    assert '<video' not in channel.writes[1]['body_html'] and '<a ' not in channel.writes[1]['body_html']
    for write in channel.writes:
        assert write['cover_url']==write['link_url']=='' and write['images']==()
    assert notification_text(channel.remote['published']['title'],channel.remote['published']['bodyHtml'])==value['notificationText']
    assert actions(channel).count('publish')==1 and 'send' not in actions(channel)
    again=preview(client,formal).json()['data']
    assert again['notificationText']==value['notificationText'] and len(channel.writes)==2
    with app.state.database() as db:
        version=db.get(m.ArticleRevision,(formal['id'],formal['publishedRevision']))
        assert '<video' in version.content and VIDEO_URL not in version.content
        assert db.scalar(select(func.count()).select_from(m.Dispatch))==0
    result=confirm(client,value['id']).json()['data']
    assert result['status']=='accepted' and result['deliveryFormat']=='video_link'
    assert '<video' not in channel.send_bodies[0] and VIDEO_URL.replace('&','&amp;') in channel.send_bodies[0]
    assert confirm(client,value['id']).json()['data']['id']==result['id']
    assert actions(channel).count('send')==1


@pytest.mark.parametrize('save_number',[1,2])
def test_completed_save_timeout_recovers_by_readback_without_duplicate_upload_or_save(client,video,save_number):
    formal,channel,_=video
    original=channel.save_draft
    writes=[0]
    def timeout(*args,**kwargs):
        result=original(*args,**kwargs)
        writes[0]+=1
        if writes[0]==save_number:
            raise TimeoutError('No raw exception text may leak')
        return result
    channel.save_draft=timeout
    first=preview(client,formal)
    assert first.status_code==502 and 'No raw' not in first.text
    second=preview(client,formal)
    assert second.status_code==200,second.text
    assert len(channel.writes)==2 and actions(channel).count('publish')==1 and 'send' not in actions(channel)


def test_final_readback_tampering_stops_publication(client,video):
    formal,channel,_=video
    original=channel.read_content
    def changed(content_id):
        result=original(content_id)
        if len(channel.writes)>=2:
            result['draft']['bodyHtml']=result['draft']['bodyHtml'].replace('点击观看','已经篡改')
        return result
    channel.read_content=changed
    failure=preview(client,formal)
    assert failure.status_code==502 and failure.json()['errorKey']=='yiyi_sync_mismatch'
    assert 'publish' not in actions(channel) and 'send' not in actions(channel)


def test_old_video_card_review_cannot_confirm_new_plain_link(app,client,video):
    formal,channel,_=video
    value=preview(client,formal).json()['data']
    with app.state.database.begin() as db:
        row=db.get(m.ManualYiyiPreview,value['id'])
        audience=json.loads(row.audience)
        audience.update(attachmentType='video',messageCount=2)
        audience.pop('deliveryFormat',None)
        row.audience=json.dumps(audience,ensure_ascii=False)
    failure=confirm(client,value['id'])
    assert failure.status_code==409 and failure.json()['errorKey']=='yiyi_preview_format_changed'
    assert 'send' not in actions(channel)


def test_completed_publish_timeout_recovers_without_duplicate_publish(client,video):
    formal,channel,_=video
    original=channel.publish
    calls=[0]
    def timeout(*args,**kwargs):
        result=original(*args,**kwargs)
        calls[0]+=1
        if calls[0]==1:
            raise TimeoutError('isolated publish response loss')
        return result
    channel.publish=timeout
    assert preview(client,formal).status_code==502
    response=preview(client,formal)
    assert response.status_code==200,response.text
    assert response.json()['data']['deliveryFormat']=='video_link'
    assert len(channel.writes)==2 and actions(channel).count('publish')==1 and 'send' not in actions(channel)


@pytest.mark.parametrize('phase',['uploading_video','saving'])
def test_unexecuted_save_timeout_is_never_blindly_retried(client,video,phase):
    formal,channel,_=video
    original=channel.save_draft
    calls=[0]
    target=1 if phase=='uploading_video' else 2
    def timeout(*args,**kwargs):
        calls[0]+=1
        if calls[0]==target:
            raise TimeoutError('isolated write not applied')
        return original(*args,**kwargs)
    channel.save_draft=timeout
    first=preview(client,formal)
    assert first.status_code==502
    second=preview(client,formal)
    assert second.status_code in (409,502)
    assert calls[0]==target and 'publish' not in actions(channel) and 'send' not in actions(channel)
