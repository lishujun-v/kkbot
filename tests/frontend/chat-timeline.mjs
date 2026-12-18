import assert from 'node:assert/strict';
import {buildTimeline, groupTimeline, streamingAnswer, isThinkingActive, captureScrollPosition, restoreScrollPosition, formatTokenCount, formatContextUsage, formatTurnUsage, latestModelUsage, contextUsageView} from '../../kkbot/webui/plugins/chat/main.js';
import {eventTime, formatDuration, processTiming, runTiming} from '../../kkbot/webui/plugins/chat/timing.js';
assert.equal(formatTokenCount(999),'999');
assert.equal(formatTokenCount(12000),'12k');
assert.equal(formatTokenCount(12234),'12.2k');
assert.equal(formatTokenCount(128000),'128k');
const usageDetails={input_tokens:11863,context_window:256000,context_percent:4.63};
assert.equal(formatContextUsage(usageDetails).text,'ctx 11.9K / 256K · 4.63%');
assert.match(formatContextUsage(usageDetails).detail,/11863 \/ 256000.*4\.63%/);
assert.equal(formatContextUsage({input_tokens:0,context_window:256000}).ratio,0);
assert.equal(formatContextUsage({input_tokens:256001,context_window:256000,context_percent:101}).ratio,100);
assert.equal(formatContextUsage({input_tokens:1000}).ratio,null);
assert.equal(formatContextUsage({input_tokens:1000}).text,'ctx 1K / — · —%');
const usage=(input_tokens,output_tokens,total_tokens,extra={})=>({
  type:'model_usage',iteration:1,input_tokens,output_tokens,total_tokens,...extra,
});
const threeRequests=[usage(9800,200,10000),usage(10700,300,11000),usage(11500,450,12000)];
assert.equal(formatTurnUsage(threeRequests.slice(0,1)).text,'↓ 9.8K • ↑ 200 • Σ 10K');
assert.equal(formatTurnUsage(threeRequests.slice(0,2)).text,'↓ 20.5K • ↑ 500 • Σ 21K');
assert.equal(formatTurnUsage(threeRequests).text,'↓ 32K • ↑ 950 • Σ 33K');
assert.match(formatTurnUsage(threeRequests).detail,/输入 32000，输出 950，总计 33000/);
const auxiliaryUsage=usage(100,0,undefined,{scope:'context_compaction'});
const childUsage={type:'subagent_event',event:usage(200,1,201)};
assert.equal(formatTurnUsage([...threeRequests,auxiliaryUsage,childUsage]).text,'↓ 32.3K • ↑ 951 • Σ 33.3K');
assert.equal(formatTurnUsage([usage(null,0),usage(10,2)]).text,'↓ 10* • ↑ 2 • Σ 12*');
assert.equal(formatTurnUsage([usage(null,null,4)]).text,'Σ 4');
assert.equal(formatTurnUsage([usage(null,0)]).text,'↑ 0');
assert.equal(formatTurnUsage([usage(null,null)]),null);
assert.equal(formatTurnUsage([]),null);
const priorUsage={type:'model_usage',input_tokens:12000};
const currentUsage={type:'model_usage',input_tokens:12234};
assert.equal(latestModelUsage({runs:[{events:[priorUsage]},{events:[currentUsage,auxiliaryUsage,childUsage,{type:'response'}]},{events:[]}]}),currentUsage);
assert.equal(latestModelUsage(null),null);
// /compact 只写压缩检查点，不会新增 model_usage 事件；此时指示器改用后端下发的压缩估算。
const reportedUsage={type:'model_usage',input_tokens:64135,context_window:250000,context_percent:25.65};
const compacted={runs:[{events:[reportedUsage]}],context_estimate:{tokens:2800,through_run:258}};
assert.equal(contextUsageView(compacted).text,'ctx 2.8K / 250K · 1.12%');
assert.match(contextUsageView(compacted).detail,/压缩后的上下文估算.*2800 \/ 250000.*下一次对话后/);
assert.equal(contextUsageView({runs:[{events:[reportedUsage]}]}).text,'ctx 64.1K / 250K · 25.65%');
assert.equal(contextUsageView({runs:[],context_estimate:{tokens:1500,through_run:3}}).text,'ctx 1.5K / — · —%');
assert.equal(contextUsageView({runs:[]}),null);
assert.equal(contextUsageView(null),null);
const events=[
  {type:'model_delta',iteration:1,kind:'thinking',content:'思'},
  {type:'model_delta',iteration:1,kind:'thinking',content:'考'},
  {type:'model_delta',iteration:1,kind:'content',content:'先查询'},
  {type:'tool_start',call_id:'1',tool:'bash',arguments:'{}'},
  {type:'tool_result',call_id:'1',content:{exit_code:0}},
  {type:'model_delta',iteration:2,kind:'thinking',content:'再检查'},
  {type:'tool_start',call_id:'2',tool:'bash',arguments:'{}'},
  {type:'tool_result',call_id:'2',content:{exit_code:1}},
  {type:'model_delta',iteration:3,kind:'content',content:'结'},
  {type:'model_delta',iteration:3,kind:'content',content:'论'},
];
const live=buildTimeline(events);
assert.deepEqual(live.map(i=>i.type),['thinking','content','tool','thinking','tool']);
assert.equal(live[0].text,'思考');
assert.equal(live[2].result.exit_code,0);
assert.equal(live[4].result.exit_code,1);
assert.equal(streamingAnswer(events).text,'结论');
const toolAfterText=[...events,{type:'tool_start',call_id:'3',tool:'bash',arguments:'{}'}];
assert.equal(streamingAnswer(toolAfterText),null);
assert.equal(buildTimeline(toolAfterText).at(-2).text,'结论');
const done=buildTimeline([...events,{type:'response',content:'结论'}]);
assert.deepEqual(done.map(i=>i.type),['thinking','content','tool','thinking','tool']);
assert.equal(buildTimeline([{type:'response',content:'你好'}]).length,0);
assert.equal(buildTimeline([...events,{type:'error'}]).at(-1).text,'结论');
const delivery='- [库乐队从零创作教程](库乐队从零创作教程.md) — 784 行 / 约 48 KB，Markdown';
const summary={type:'model_delta',iteration:4,kind:'content',content:'\n\n'+delivery};
const boundedReply={type:'response',stop_reason:'iteration_limit',content:'已达到最大执行轮数，以下是当前进展：\n\n'+summary.content};
assert.deepEqual(buildTimeline([...toolAfterText,summary,boundedReply]),buildTimeline(toolAfterText));
assert.deepEqual(buildTimeline([...toolAfterText,summary,{...boundedReply,stop_reason:'repeated_tool_batch'}]),
  buildTimeline(toolAfterText));
assert.deepEqual(buildTimeline([...toolAfterText,{...boundedReply,content:'已达到最大执行轮数'}]),buildTimeline(toolAfterText));
const thinking=[{type:'node',node:'llm',status:'running'},
  {type:'model_delta',kind:'thinking',iteration:1,content:'正在思考'}];
assert.equal(isThinkingActive(thinking,buildTimeline(thinking),0,'running'),true);
const finished=[...thinking,{type:'node',node:'llm',status:'completed'}];
assert.equal(isThinkingActive(finished,buildTimeline(finished),0,'running'),false);
assert.equal(isThinkingActive(thinking,buildTimeline(thinking),0,'cancelled'),false);
const interrupted=[...thinking,{type:'model_delta',kind:'content',iteration:1,content:'结果'}];
assert.equal(isThinkingActive(interrupted,buildTimeline(interrupted),0,'running'),false);
const scroller={scrollTop:100,scrollHeight:1000,clientHeight:300};
const reading=captureScrollPosition(scroller);
scroller.scrollTop=0;scroller.scrollHeight=1200;
restoreScrollPosition(scroller,reading);
assert.equal(scroller.scrollTop,100);
scroller.scrollTop=880;
const following=captureScrollPosition(scroller);
scroller.scrollHeight=1400;restoreScrollPosition(scroller,following);
assert.equal(scroller.scrollTop,1400);
scroller.scrollTop=100;
assert.equal(captureScrollPosition(scroller,true).follow,true);

// Intermediate text separates independently rendered process boxes in event order.
const alternating=[
  {type:'model_delta',kind:'content',iteration:1,content:'先查询'},
  {type:'tool_start',call_id:'a',tool:'bash',arguments:'{}'},
  {type:'tool_result',call_id:'a',content:{exit_code:0}},
  {type:'model_delta',kind:'content',iteration:2,content:'继续检查'},
  {type:'model_delta',kind:'thinking',iteration:2,content:'分析中'},
  {type:'tool_start',call_id:'b',tool:'bash',arguments:'{}'},
  {type:'tool_result',call_id:'b',content:{exit_code:1}},
  {type:'model_delta',kind:'content',iteration:3,content:'最终结果'},
];
for(const suffix of [[],[{type:'response',content:'最终结果'}]]){
  const groups=groupTimeline(buildTimeline([...alternating,...suffix]));
  assert.deepEqual(groups.map(group=>group.type),['content','process','content','process']);
  assert.equal(groups[0].item.text,'先查询');
  assert.deepEqual(groups[3].items.map(entry=>entry.item.type),['thinking','tool']);
  assert.equal(groups[3].items[1].item.result.exit_code,1);
}
assert.equal(streamingAnswer(alternating).text,'最终结果');
const failedGroups=groupTimeline(buildTimeline([...alternating,{type:'error'}]));
assert.equal(failedGroups.at(-1).item.text,'最终结果');

// Partial tool-call chunks classify text as intermediate without claiming execution.
const generating=[{type:'model_delta',iteration:1,kind:'content',content:'继续处理'},
  {type:'model_delta',iteration:1,kind:'tool_call',content:''}];
assert.equal(streamingAnswer(generating),null);
assert.deepEqual(groupTimeline(buildTimeline(generating)).map(group=>group.type),['content']);
const executing=[...generating,{type:'tool_start',call_id:'x',tool:'bash',arguments:'{}'}];
assert.deepEqual(buildTimeline(executing).map(item=>item.type),['content','tool']);
assert.equal(groupTimeline(buildTimeline([...generating,{type:'cancelled'}])).at(-1).item.text,'继续处理');

const stamp=(seconds,event)=>({...event,timestamp:new Date(seconds*1000).toISOString()});
const timed=[
  stamp(1,{type:'queued'}),
  stamp(3,{type:'started'}),
  stamp(4,{node:'llm',status:'running',iteration:1}),
  stamp(5,{type:'model_delta',kind:'thinking',iteration:1,content:'分析'}),
  stamp(6,{type:'model_delta',kind:'content',iteration:1,content:'开始查询'}),
  stamp(7,{type:'tool_start',call_id:'a'}),
  stamp(8,{type:'tool_start',call_id:'b'}),
  stamp(9,{type:'tool_result',call_id:'b',content:{}}),
  stamp(11,{type:'tool_result',call_id:'a',content:{}}),
  stamp(14,{type:'response',content:'已查询'}),
];
const timedGroups=groupTimeline(buildTimeline(timed));
assert.deepEqual(runTiming({events:timed,status:'completed'}),{start:3000,end:14000});
assert.deepEqual(processTiming(timedGroups[0],14000,false),{start:4000,end:6000,active:false});
assert.deepEqual(processTiming(timedGroups[2],14000,false),{start:7000,end:11000,active:false});
const partial=timed.slice(0,8);
assert.deepEqual(processTiming(groupTimeline(buildTimeline(partial))[2],9000,true),{start:7000,end:9000,active:true});
assert.deepEqual(runTiming({events:partial,status:'interrupted',ended:stamp(120,{}).timestamp}),{start:3000,end:9000});
assert.equal(runTiming({events:timed.slice(0,1),status:'queued'}).start,null);
assert.equal(eventTime({timestamp:'invalid'}),null);
assert.equal(formatDuration(3659000),'1 小时 0 分 59 秒');
