const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const assert=require('node:assert/strict');
const test=require('node:test');
const display=require('../utils/fireDisplay.js');
const navigation=require('../utils/fireNavigation.js');
const source='https://fire.example.test/api/fire/files/video-grant';
const html='<p>视频前</p><video controls src="'+source+'"></video><p>视频后</p>';
function pageHarness(file='packageFire/pages/newsDetail/newsDetail.js'){
  let definition,calls=0;const timers=[],paused=[],routes=[];
  const article={id:'article-1',title:'视频资讯',content:html,publishedAt:'2026-12-01T01:00:00Z',mediaExpiresAt:new Date(Date.now()+60000).toISOString()};
  const api={getFireNewsDetail:async()=>{calls++;return article;},resolveFireVideoSource:src=>src,getFireNotices:async()=>[article]};
  const wx={getStorageSync:()=>'',createVideoContext:id=>({pause:()=>paused.push(id)}),navigateTo:value=>routes.push(value.url)};
  vm.runInNewContext(fs.readFileSync(path.join(__dirname,'..',file),'utf8'),{Page:value=>{definition=value},wx,Date,console,setTimeout:fn=>{timers.push(fn);return timers.length},clearTimeout:()=>{},require:name=>name.includes('config.js')?{Config:{fire:{baseURL:'https://fire.example.test'}}}:name.includes('fireApi')?api:name.includes('fireDisplay')?display:navigation});
  const page={...definition,data:structuredClone(definition.data),setData(value){Object.assign(this.data,value)}};
  if(page.onLoad)page.onLoad({id:'article-1'});
  return {page,timers,paused,routes,get calls(){return calls}};
}
test('video blocks retain the text/video order and stable keys',()=>{
  const blocks=display.splitFireArticle(html);assert.deepEqual(blocks.map(block=>block.type),['html','video','html']);assert.equal(blocks[1].src,source);assert.equal(new Set(blocks.map(block=>block.key)).size,3);
});
for(const src of ['javascript:bad()','http://fire.example.test/a.mp4','http://tmp/forged.mp4','https://outside.test/a.mp4'])test('video parser rejects unsupported source '+src,()=>{
  const blocks=display.splitFireArticle('<p>保留文字</p><video src="'+src+'"></video>');assert.equal(blocks.some(block=>block.type==='video'),false);assert.ok(blocks[0].html.includes('保留文字'));
});
test('detail page exposes native video blocks in the original order',async()=>{
  const h=pageHarness();await h.page.loadArticle();assert.equal(h.page.data.status,'ready');assert.deepEqual(h.page.data.blocks.map(block=>block.type),['html','video','html']);assert.equal(h.page.data.blocks[1].src,source);
});
test('media timer does not replace a playing video, then refreshes after pause',async()=>{
  const h=pageHarness();await h.page.loadArticle();h.page.videoPlay({currentTarget:{dataset:{key:'block-1'}}});h.timers[0]();assert.equal(h.calls,1);
  h.page.data.article.mediaExpiresAt=new Date(Date.now()-1000).toISOString();h.page.videoPause({currentTarget:{dataset:{key:'block-1'}}});await new Promise(resolve=>setImmediate(resolve));assert.equal(h.calls,2);
});
test('failed video can refresh and leaving the page pauses native playback',async()=>{
  const h=pageHarness();await h.page.loadArticle();h.page.videoError({currentTarget:{dataset:{key:'block-1'}}});assert.equal(h.page.data.blocks[1].failed,true);
  await h.page.loadArticle();assert.equal(h.page.data.blocks[1].failed,false);h.page.onHide();assert.deepEqual(h.paused,['fire-video-1']);assert.equal(h.page._pageVisible,false);
});
test('fixed video notices reuse the full article detail page',async()=>{
  const h=pageHarness('packageFire/pages/home/home.js');await h.page.loadNotices();assert.equal(h.page.data.notices[0].hasVideo,true);assert.equal(h.page.data.notices[0].content.includes('<video'),false);
  h.page.openNotice({currentTarget:{dataset:{id:'article-1'}}});assert.equal(h.routes[0],'/packageFire/pages/newsDetail/newsDetail?id=article-1');
});
