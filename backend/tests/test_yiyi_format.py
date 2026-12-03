"""Deterministic text with an optional trailing attachment; no real delivery I/O."""
import hashlib
import json
import re
import pytest
from app import models as m
from app.errors import DomainError
from app.yiyi_content import notification_document, notification_text, delivery_details, content_fingerprint, export_draft
from conftest import publish
from test_yiyi_configured import preview, confirm, connected
from app.yiyi_fixed import ConfiguredYiyi


def test_user_example_removes_blank_blocks_entities_and_preserves_text_after_media():
    html = ('<h2>111</h2><h3>222</h3><p>333</p><p>&amp;#x20;</p><ol>'
        '<li><p>444</p></li><li><p>555</p></li><li><p>666</p></li><li><p>777</p></li></ol>'
        '<blockquote><h2>一、事故经过</h2><p>按时间顺序写清起火点、蔓延过程和处置结果。</p>'
        '<p> </p><img src="https://media.example.invalid/one.png"><h2>二、隐患剖析</h2>'
        '<p>列出直接原因和可以避免的管理漏洞。</p><ul><li><p></p></li></ul>'
        '<h2>三、警示总结</h2><blockquote><p>写一句给员工的警示。</p></blockquote><p>&nbsp;</p></blockquote>')
    document = notification_document('test', html)
    expected = ('《test》\n正文：\n111\n222\n333\n444\n555\n666\n777\n一、事故经过\n'
        '按时间顺序写清起火点、蔓延过程和处置结果。\n（如图）\n二、隐患剖析\n'
        '列出直接原因和可以避免的管理漏洞。\n三、警示总结\n写一句给员工的警示。')
    assert document['notificationText'] == expected
    assert document['messageCount'] == 2 and document['attachmentType'] == 'image'
    assert document['bodyHtml'].count('<p>') == document['bodyHtml'].count('<img ') == 1
    assert document['bodyHtml'].endswith('</p><img src="https://media.example.invalid/one.png">')
    assert notification_text(document['title'], document['bodyHtml']) == expected
    assert '&#x20;' not in document['bodyHtml'] and '\n\n' not in expected
    assert '<ol>' not in document['bodyHtml'] and '<blockquote>' not in document['bodyHtml']


@pytest.mark.parametrize('space', ['&#x20;', '&#32;', '&nbsp;', '&#160;', '&amp;#x20;', '&amp;amp;#x20;', '\u00a0', '\u3000', '\u200b', '\ufeff'])
def test_whitespace_only_paragraphs_are_removed_without_losing_neighbors(space):
    document = notification_document('题', '<p>甲</p><p>' + space + '</p><p>乙</p><img src="https://media.example.invalid/one.png">')
    assert document['notificationText'] == '《题》\n正文：\n甲\n乙\n（如图）'


@pytest.mark.parametrize('node,marker,kind', [
    ('<img src="https://media.example.invalid/one.png">', '（如图）', 'image'),
    ('<video src="https://media.example.invalid/one.mp4"></video>', '（见视频）', 'video'),
    ('<video><source src="https://media.example.invalid/one.mp4"></video>', '（见视频）', 'video')])
def test_media_original_position_is_a_reference_and_actual_media_is_last(node, marker, kind):
    value = notification_document('题', '<p>前文' + node + '后文</p>')
    assert value['notificationText'] == '《题》\n正文：\n前文' + marker + '后文'
    assert value['bodyHtml'].startswith('<p>前文' + marker + '后文</p>')
    assert value['attachmentType'] == kind and value['messageCount'] == 2
    assert value['notificationText'].count(marker) == 1
    assert notification_text(value['title'], value['bodyHtml']) == value['notificationText']


def test_decoded_entities_stay_text_and_emoji_joiners_are_preserved():
    value = notification_document('题', '<p>&amp;lt;script&amp;gt;正文👨‍👩‍👧&amp;amp;安全</p><img src="https://media.example.invalid/one.png">')
    assert '<script>' not in value['bodyHtml']
    assert '<script>正文👨‍👩‍👧&安全' in value['notificationText']
    assert '&lt;script&gt;' in value['bodyHtml']


@pytest.mark.parametrize('kind', ['news', 'notice'])
def test_text_only_publication_and_delivery_are_allowed(app, client, article, kind):
    from test_yiyi_publication import Upstream
    if kind == 'notice':
        article = client.put('/api/fire/admin/v1/articles/' + article['id'], json={
            'revision': article['revision'], 'publicationVersion': article['publicationVersion'],
            'title': article['title'], 'content': article['content'], 'kind': kind}).json()['data']
    formal = publish(client, article).json()['data']
    app.state.test_identity.permissions.add('fire.content.send')
    channel = Upstream()
    app.state.providers.manual_yiyi = ConfiguredYiyi(channel, 'org-a', [])
    response = preview(client, formal)
    assert response.status_code == 200, response.text
    value = response.json()['data']
    assert value['messageCount'] == 1 and value['attachmentType'] is None
    assert value['notificationText'] == '《消防知识》\n正文：\n人离断电'
    assert not any(call[0] == 'send' for call in channel.calls)
    assert '<img' not in channel.remote['published']['bodyHtml'] and '<video' not in channel.remote['published']['bodyHtml']
    result = confirm(client, value['id'])
    assert result.status_code == 200 and result.json()['data']['status'] == 'accepted', result.text
    assert confirm(client, value['id']).status_code == 200
    assert sum(call[0] == 'send' for call in channel.calls) == 1


@pytest.mark.parametrize('media', ['<img src="x"><img src="x">', '<img src="x"><video src="y"></video>', '<video><source src="x"><source src="y"></video>'])
def test_multiple_attachments_cannot_be_flattened_into_valid_delivery(media):
    with pytest.raises(DomainError) as failure:
        notification_document('题', '<p>正文</p>' + media)
    assert failure.value.key == 'article_attachment_limit'


def test_unicode_limit_counts_media_reference_and_does_not_split():
    media = '<img src="https://media.example.invalid/one.png">'
    prefix = len(notification_document('题', '<p>x</p>' + media)['notificationText']) - 1
    assert len(delivery_details('题', '<p>' + '😀' * (1000-prefix) + '</p>' + media)['notificationText']) == 1000
    with pytest.raises(DomainError) as failure:
        delivery_details('题', '<p>' + '😀' * (1001-prefix) + '</p>' + media)
    assert failure.value.key == 'yiyi_text_too_long'


def test_export_one_text_block_and_media_preserves_local_rich_text(app, notification_article):
    identity = app.state.providers.identity.current_identity('tester', 'org-a')
    with app.state.database() as db:
        version = db.get(m.ArticleRevision, (notification_article['id'], notification_article['revision']))
        original = version.content
        draft = export_draft(db, app.state.settings, identity, version)
        assert version.content == original
        assert draft['body_html'].count('<p>') == draft['body_html'].count('data:image/png;base64,') == 1
        assert draft['body_html'].index('（如图）') < draft['body_html'].index('<img ')
        assert draft['cover_url'] == draft['link_url'] == '' and draft['images'] == ()


def test_preview_persists_exact_text_and_confirm_rejects_attachment_changes(app, client, connected):
    formal, channel, _ = connected
    response = preview(client, formal)
    assert response.status_code == 200, response.text
    value = response.json()['data']
    assert value['messageCount'] == 2 and value['attachmentType'] == 'image'
    assert value['notificationText'] == '《消防知识》\n正文：\n人离断电\n（如图）'
    assert value['textCodePoints'] == len(value['notificationText'])
    with app.state.database.begin() as db:
        revision = db.get(m.ArticleRevision, (formal['id'], formal['publishedRevision']))
        revision.content = re.sub(r'<img[^>]*>', '', revision.content)
    failure = confirm(client, value['id'])
    assert failure.status_code == 409 and failure.json()['errorKey'] == 'yiyi_preview_format_changed'
    assert not channel.calls


def test_previous_layout_fingerprint_is_invalid_for_unchanged_article():
    source = {'title': '题', 'summary': '', 'bodyHtml': '<p>甲</p><img src="x"><p>乙</p>',
        'deliveryLayout': 'text-single-attachment-v1', 'coverUrl': '', 'linkUrl': '', 'images': []}
    old = hashlib.sha256(json.dumps(source, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    assert old != content_fingerprint(source['title'], source['summary'], source['bodyHtml'])


def test_old_or_tampered_preview_cannot_confirm_without_matching_message_review(app, client, connected):
    formal, channel, _ = connected
    value = preview(client, formal).json()['data']
    with app.state.database.begin() as db:
        snapshot = db.get(m.ManualYiyiPreview, value['id'])
        audience = json.loads(snapshot.audience)
        audience.pop('messageCount')
        snapshot.audience = json.dumps(audience, ensure_ascii=False)
    failure = confirm(client, value['id'])
    assert failure.status_code == 409 and failure.json()['errorKey'] == 'yiyi_preview_format_changed'
    assert not channel.calls


def test_readback_accepts_jsoup_indentation_after_breaks_but_rejects_changed_words():
    from app.yiyi_publication import draft_snapshot
    expected = {'title': '题', 'summary': '', 'body_html': '<p>甲<br>乙<br>（如图）</p><img src="data:image/png;base64,YQ==">'}
    remote = {'fixedPromo': False, 'draft': {'draftRevision': 4, 'title': '题', 'summary': '甲 乙 （如图）',
        'bodyText': '甲 乙 （如图）', 'bodyHtml': '<p>甲<br>\n 乙<br>\n （如图）</p><img src="https://media.example.invalid/one.png">',
        'coverUrl': '', 'linkUrl': '', 'images': []}}
    value = draft_snapshot(remote, expected, False, 4)
    assert value['bodyHtml'].startswith('<p>甲<br>乙<br>（如图）</p>')
    remote['draft']['bodyHtml'] = remote['draft']['bodyHtml'].replace('乙', '已改写正文')
    with pytest.raises(DomainError):
        draft_snapshot(remote, expected, False, 4)
