const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const data={BOT_TOKEN:'1:mock',CHAT_ID:'123',NEWS_START:'1'};
const props={getProperty:k=>data[k],getProperties:()=>({...data}),setProperty:(k,v)=>data[k]=v};
let sent=[],fail=true;
const msg={payload:{headers:[{name:'From',value:'Google Alerts <googlealerts-noreply@google.com>'}]},snippet:'Firm bags a new export order',internalDate:Date.now(),threadId:'abc'};
const ctx={LockService:{getScriptLock:()=>({tryLock:()=>true,releaseLock(){}})},
PropertiesService:{getScriptProperties:()=>props},
Gmail:{Users:{Messages:{list:()=>({messages:[{id:'a'}]}),get:()=>msg}}},
UrlFetchApp:{fetch:(url,options)=>{if(fail) throw Error(url);sent.push(JSON.parse(options.payload));return {getResponseCode:()=>200,getContentText:()=>'{"ok":true}'}}}};
vm.runInNewContext(fs.readFileSync(__dirname+'/News.gs','utf8'),ctx);
assert.equal(ctx.newsText_({...msg,snippet:'Weather'}),'');
assert.equal(ctx.newsText_({...msg,payload:{headers:[]}}),'');
assert.throws(ctx.checkNews,/Telegram delivery failed/);
assert.equal(data.news_a,undefined);
fail=false;ctx.checkNews();ctx.checkNews();
assert.equal(sent.length,1);assert.match(sent[0].text,/Unverified/);
assert.equal(sent[0].chat_id,'123');
console.log('PASS: sender, keywords, retry, deduplication, label, destination');
