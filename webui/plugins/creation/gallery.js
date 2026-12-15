import {button, element, icon} from './ui.js';

export function createGallery(gallery, editors, newProject, add) {
  const toolbar = element('div', 'creation-toolbar');
  const filters = element('div', 'creation-filters');
  const search = element('input');
  search.type = 'search';
  search.placeholder = '搜索项目';
  search.setAttribute('aria-label', search.placeholder);
  const field = element('label');
  field.append(icon('search'), search);
  const actions = element('div', 'creation-heading-actions');
  actions.append(field, add);
  const categories = element('div', 'creation-categories');
  categories.append(filters);
  toolbar.append(categories, actions);
  const list = element('ul', 'creation-projects');
  const empty = element('div', 'creation-empty');
  const start = button('新建第一个项目', 'rail-page-action', 'plus');
  start.onclick = newProject;
  gallery.append(toolbar, list, empty);
  let category = '';
  let catalog;

  function filter() {
    if (!catalog) return;
    for (const control of filters.children) {
      control.setAttribute('aria-pressed', String(control.dataset.value === category));
    }
    const query = search.value.trim().toLowerCase();
    let matches = 0;
    catalog.projects.forEach((project, index) => {
      const show = (!category || category === project.template) && project.title.toLowerCase().includes(query);
      list.children[index].hidden = !show;
      if (show) matches++;
    });
    empty.hidden = matches > 0;
    if (!matches) {
      empty.textContent = catalog.projects.length ? '未找到匹配的项目' : '把第一个想法写下来，或者画一笔。';
      if (!catalog.projects.length) empty.append(start);
    }
  }
  search.oninput = filter;

  function show(data) {
    catalog = data;
    filters.replaceChildren();
    for (const key of ['', 'patent', 'image', 'music', 'blank']) {
      const control = button(key ? data.templates[key].label : '全部项目', 'rail-page-action');
      control.dataset.value = key;
      control.onclick = () => { category = key; filter(); };
      filters.append(control);
    }
    list.replaceChildren();
    const date = new Intl.DateTimeFormat('zh-CN', {month: 'long', day: 'numeric'});
    for (const project of data.projects) {
      const item = element('li');
      const link = element('a', 'creation-project-link');
      link.href = '#creation/' + project.id;
      const template = data.templates[project.template];
      const cover = element('canvas');
      cover.width = 810;
      cover.height = 344;
      cover.setAttribute('aria-hidden', 'true');
      const variant = parseInt(project.id[0], 16) % 2;
      const art = {patent: variant ? 'garden' : 'circuit', image: variant ? 'sun' : 'forest',
        music: 'wave', blank: 'notes'};
      paint(cover, art[project.template]);
      const meta = element('small');
      const updated = editors.get(project.id)?.dirty() ? '有改动待保存' : date.format(new Date(project.updated)) + '更新';
      meta.append(icon(template.icon), template.label, element('span', '', updated));
      link.append(cover, element('strong', '', project.title), meta);
      item.append(link);
      list.append(item);
    }
    filter();
  }
  function context() {
    const projects = catalog?.projects.filter((_, i) => !list.children[i].hidden) ?? [];
    return {category, search: search.value, total: projects.length,
      projects: projects.slice(0, 40).map(({id, title, template}) => ({id, title, template}))};
  }
  return {show, context};
}

function paint(canvas, cover) {
  const ctx = canvas.getContext('2d');
  const {width:w,height:h} = canvas;
  const palette = {
    circuit:['#e7edf7','#6280a9'],forest:['#183941','#aac5c2'],wave:['#e9e2f1','#6f5184'],
    notes:['#f3eadb','#976c50'],sun:['#ead9b9','#805346'],garden:['#dfe9dd','#57795f']
  };
  const [bg,ink] = palette[cover];
  ctx.fillStyle = bg;
  ctx.fillRect(0,0,w,h);
  ctx.strokeStyle = ink;
  ctx.fillStyle = ink;
  ctx.lineWidth = 3;
  ctx.lineJoin = 'round';
  ctx.lineCap = 'round';
  const point = (x,y) => [x*w,y*h];
  function line(points) {
    ctx.beginPath();
    points.forEach(([x,y],index) => ctx[index ? 'lineTo':'moveTo'](...point(x,y)));
    ctx.stroke();
  }
  function circle(x,y,r,fill=true) {
    ctx.beginPath();
    ctx.arc(x*w,y*h,r*h,0,Math.PI*2);
    if (fill) ctx.fill(); else ctx.stroke();
  }
  function box(x,y,ww,hh,fill=false) {
    ctx.beginPath();
    ctx.roundRect(x*w,y*h,ww*w,hh*h,8);
    if (fill) ctx.fill(); else ctx.stroke();
  }
  function dotGrid() {
    ctx.globalAlpha=.22;
    for(let y=13;y<h;y+=15) for(let x=13;x<w;x+=15) ctx.fillRect(x,y,2,2);
    ctx.globalAlpha=1;
  }
  if (cover === 'circuit' || cover === 'garden') {
    dotGrid();
    const nodes = cover === 'circuit' ? [[.15,.40],[.41,.26],[.67,.40],[.41,.66]] : [[.15,.29],[.43,.29],[.71,.29],[.43,.66]];
    nodes.forEach(([x,y],i) => {
      if(i === 3) return;
      const [targetX,targetY] = nodes[3];
      line([[x+.071,y+.19],[x+.071,.59],[targetX+.071,.59],[targetX+.071,targetY]]);
    });
    nodes.forEach(([x,y],i) => {
      ctx.fillStyle = i===3 ? ink : bg;
      box(x,y,.142,.19,true); box(x,y,.142,.19);
      ctx.fillStyle=i===3 ? bg:ink;
      for(let j=0;j<3;j++) circle(x+.053+j*.018,y+.098,.010);
    });
    ctx.fillStyle=ink;
    for (const x of [.07,.9]) for (let i=0;i<3;i++) circle(x,.35+i*.15,.009);
    return;
  }
  if (cover === 'forest') {
    const sky=ctx.createLinearGradient(0,0,0,h);
    sky.addColorStop(0,'#203a47'); sky.addColorStop(.7,'#9fb4b4'); sky.addColorStop(1,'#364f52');
    ctx.fillStyle=sky; ctx.fillRect(0,0,w,h);
    ctx.fillStyle='#d8ded2'; circle(.66,.28,.145);
    for(let layer=0;layer<5;layer++) {
      ctx.fillStyle=['#6b8d8d','#567677','#486668','#304e54','#223940'][layer];
      ctx.beginPath();ctx.moveTo(0,h);
      for(let x=0;x<=w;x+=9) {
        const angle=x/w*12+layer*1.53;
        const y=h*(.56+layer*.085+Math.sin(angle)*.115+Math.cos(angle*2.13)*.037);
        ctx.lineTo(x,y);
      }
      ctx.lineTo(w,h);ctx.fill();
    }
    return;
  }
  if (cover === 'wave') {
    ctx.globalAlpha=.35;
    for(let i=1;i<6;i++) line([[.08,i*.14],[.92,i*.14]]);
    ctx.globalAlpha=1;
    for(let i=0;i<145;i++) {
      const x=.08+.84*i/144;
      const a=.035+.35*Math.sin(i/144*Math.PI)*(Math.sin(i*.34)**2)*(.5+.5*Math.cos(i*.08)**2);
      ctx.globalAlpha=.42+.55*Math.sin(i*.21)**2;
      line([[x,.5-a],[x,.5+a]]);
    }
    ctx.globalAlpha=1;
    return;
  }
  if (cover === 'notes') {
    ctx.translate(w*.49,h*.55);ctx.rotate(-.10);ctx.translate(-w*.49,-h*.55);
    ctx.fillStyle='#faf5eb';box(.20,.16,.59,.69,true);
    ctx.globalAlpha=.52;
    for(let i=0;i<5;i++) line([[.27,.31+i*.09],[.65-(i%3)*.045,.31+i*.09]]);
    ctx.globalAlpha=1;
    circle(.71,.62,.06,false);
    line([[.68,.65],[.71,.58],[.74,.65]]);
    return;
  }
  ctx.fillStyle='#f4bc74';circle(.65,.47,.34);
  ctx.fillStyle='#bf795d';circle(.66,.47,.22);
  ctx.fillStyle='#e9a071';
  for(let i=0;i<4;i++) {
    ctx.beginPath();ctx.moveTo(0,h*.87);ctx.bezierCurveTo(w*.27,h*(.04+i*.14),w*.65,h*(.9+i*.035),w,h*(.55+i*.13));
    ctx.lineTo(w,h);ctx.lineTo(0,h);ctx.closePath();ctx.fill();
    ctx.fillStyle=['#d18a68','#b97258','#925246','#7a4b40'][i];
  }
}
