const pages=[
['首页','帮我把周末的徒步记录做成一期《山野手记》。','整理笔记|提取路线|排版成稿','整理好了。正文按三段路程展开，封面用了你画的山脊线。','交付预览','第一期 · 风吹过山脊','清晨六点，林间还挂着雾。走出最后一排松树，才看见太阳从山背后探出头来。'],
['工作空间','这期用到了哪些文件？','浏览项目目录|核对引用','原始笔记和插画已分开归档。','文件目录','山野手记 / 第一期','笔记　　林间路线.md\n插画　　日出.svg\n成稿　　第一期.html'],
['资料空间','沿途有哪些值得记录的植物？','检索笔记|展开相邻知识','找到了林间段的两张观察卡片。','关联知识','林间路线','林间路线 → 松林 → 落针层\n林间路线 → 溪谷 → 蕨类'],
['创作中心','按草图画一张封面，保留远山。','读取草图|绘制矢量图','保留了三层山脊，把日出放在右上方。','插画预览','日出 · 第二稿','矢量插画　/　远山、松林与晨雾'],
['定时任务','每周日晚上帮我整理本周的徒步笔记。','检查日程|创建任务','每周日 20:00 整理一次，完成后提醒你。','任务记录','每周徒步小结','周日 20:00　·　已完成\n合并了 3 份观察笔记'],
['讨论空间','标题用《登顶》还是《风吹过山脊》？','编辑提出建议|读者反馈|总结','建议用第二个，更符合这篇手记的节奏。','讨论摘要','风吹过山脊','编辑　标题可以呼应开头的松林。\n读者　我更想知道路上发生的事。'],
['KKApps','用一个小应用展示这次徒步的行程。','提取地点|生成行程卡片','行程卡片已整理好，可以按时间查看。','应用预览','山间一日','06:00　松林入口\n07:30　溪谷石桥\n09:10　山脊观景台']
];
const el=id=>document.getElementById(id);
function show(i){
const [label,q,steps,r,k,t,o]=pages[i];
for(const [id,value] of Object.entries({question:q,reply:r,kind:k,title:t,output:o}))el(id).textContent=value;
el('steps').replaceChildren(...steps.split('|').map(s=>{const item=document.createElement('li');item.textContent=s;return item}));
document.querySelectorAll('nav button').forEach((b,j)=>b.setAttribute('aria-pressed',i===j));
}
pages.forEach(([name],i)=>{const b=document.createElement('button');b.textContent=name;b.onclick=()=>show(i);document.querySelector('nav').append(b)});
show(0);
