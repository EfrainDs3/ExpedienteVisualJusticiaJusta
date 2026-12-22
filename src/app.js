(function () {
  'use strict';
  const $ = function (id) { return document.getElementById(id); };
  const esc = function (v) { return String(v == null ? '' : v).replace(/[&<>"']/g, function (c) { return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]; }); };
  const norm = function (v) { return String(v || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase(); };
  const iconPaths = {
    home: '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
    layers: '<path d="m12 3 9 5-9 5-9-5 9-5Zm-9 9 9 5 9-5M3 16l9 5 9-5"/>',
    time: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    file: '<path d="M14 2H5v20h14V7l-5-5Z"/><path d="M14 2v6h5M8 12h8M8 16h6"/>',
    hearing: '<path d="m14 3 7 7-4 4-7-7 4-4Zm-9 9 5 5M3 21l11-11M14 21h8"/>',
    note: '<path d="M13 4H4v17h17v-9M9 15l1-4L19 2l4 4-9 9-5 1ZM17 4l4 4"/>',
    search: '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/>',
    check: '<path d="m5 12 4 4L19 6"/>',
    close: '<path d="m6 6 12 12M6 18 18 6"/>',
    more: '<circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/>',
    plus: '<path d="M12 5v14M5 12h14"/>',
    download: '<path d="M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5"/>',
    people: '<circle cx="9" cy="8" r="3"/><path d="M3 21v-3a6 6 0 0 1 12 0v3M16 5a3 3 0 0 1 0 6m3 10v-4a5 5 0 0 0-2-4"/>',
    focus: '<path d="M8 3H3v5m13-5h5v5M3 16v5h5m13-5v5h-5"/>',
    printer: '<path d="M6 9V3h12v6M6 18H3V9h18v9h-3M6 14h12v7H6zM17 12h1"/>'
  };
  const ico = function (name) { return '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'+(iconPaths[name] || iconPaths.file)+'</svg>'; };
  const stageIds = ['preliminar', 'preparatoria', 'intermedia', 'juicio'];
  let data = JSON.parse($('case-data').textContent);
  let storageOK = true;
  let modalReturn = null;
  let readerReturn = null;
  let toastTimer;
  let pendingImport = null;
  let noteTimer;
  let state = {page:'resumen', stage:null, hearing:'apertura', query:'', type:'', docStage:'', font:18, reader:null, focus:false};
  const storageKey = function () { return 'expediente-visual:v1:'+data.case.id; };
  const activeKey = 'expediente-visual:active:'+location.pathname;
  const stage = function (id) { return data.stages.find(function (s) { return s.id === id; }); };
  const byId = function (id) { return data.events.find(function (e) { return e.id === id; }); };
  const sorted = function (events) { return events.slice().sort(function (a,b) { return a.date.localeCompare(b.date) || a.id.localeCompare(b.id); }); };
  const date = function (v, short) { return new Date(v+'T12:00:00').toLocaleDateString('es-PE', short ? {day:'2-digit', month:'short'} : {day:'2-digit',month:'long',year:'numeric'}); };
  const isReviewed = function (id) { return (data.reviewed || []).includes(id); };
  const tag = function (label, style) { return '<span class="tag '+(style || '')+'">'+esc(label)+'</span>'; };
  const button = function (text, action, id, style, icon) { return '<button type="button" class="button '+(style || 'secondary small')+'" data-action="'+action+'"'+(id ? ' data-id="'+esc(id)+'"' : '')+'>'+(icon ? ico(icon) : '')+esc(text)+'</button>'; };
  function toast(message, error) {
    clearTimeout(toastTimer);
    $('toast').textContent = message;
    $('toast').className = 'toast show'+(error ? ' error' : '');
    toastTimer = setTimeout(function () { $('toast').className = 'toast'; }, 5000);
  }
  function validate(value) {
    if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error('La copia debe contener un expediente.');
    const str = function (v, name, max, empty) {
      if (typeof v !== 'string' || (!empty && !v.trim()) || v.length > (max || 10000)) throw new Error('Revisa el campo '+name+'.');
      return v;
    };
    const strings = function (v, name, max) {
      if (!Array.isArray(v) || v.length > (max || 100)) throw new Error('Revisa la lista '+name+'.');
      return v.map(function (s) { return str(s,name,100000,true); });
    };
    const identifier = function (v, name) { str(v,name,64); if(!/^[a-zA-Z0-9_-]+$/.test(v)) throw new Error('El identificador '+name+' contiene caracteres no admitidos.'); return v; };
    if (!value.case || !Array.isArray(value.events) || value.events.length > 2000 || !Array.isArray(value.stages) || value.stages.length !== 4 || !Array.isArray(value.hearing) || value.hearing.length > 20) throw new Error('La estructura del expediente está incompleta. Usa una copia exportada por esta aplicación.');
    const c = value.case;
    const clean = {schemaVersion:1,updatedAt:typeof value.updatedAt==='string'?value.updatedAt:'',case:{id:identifier(c.id,'expediente'),title:str(c.title,'título',250),subtitle:str(c.subtitle||'','subtítulo',500,true),summary:str(c.summary||'','resumen',10000,true),centralQuestion:str(c.centralQuestion||'','pregunta central',2000,true),isDemo:c.isDemo !== false,parties:[],milestones:[],pending:strings(c.pending||[],'pendientes')},stages:[],events:[],hearing:[],notes:{},reviewed:[]};
    if (!Array.isArray(c.parties||[]) || (c.parties||[]).length>200 || !Array.isArray(c.milestones||[]) || (c.milestones||[]).length>50) throw new Error('La información general es demasiado extensa.');
    clean.case.parties=(c.parties||[]).map(function(p){return {name:str(p.name,'persona',200),role:str(p.role||'','rol',1000,true)};});
    clean.case.milestones=(c.milestones||[]).map(function(p){return {label:str(p.label,'hito',200),value:str(p.value,'valor del hito',1000,true)};});
    const usedStages=new Set();
    clean.stages=value.stages.map(function(s){if(!stageIds.includes(s.id)||usedStages.has(s.id))throw new Error('Las cuatro etapas deben tener identificadores únicos.');usedStages.add(s.id);return {id:s.id,label:str(s.label,'etapa',100),description:str(s.description||'','descripción de etapa',2000,true)};});
    const used=new Set();
    clean.events=value.events.map(function(e){
      identifier(e.id,'actuación'); if(used.has(e.id))throw new Error('Hay una actuación repetida: '+e.id+'.'); used.add(e.id);
      if(!stageIds.includes(e.stage))throw new Error('Etapa no válida en '+e.id+'.');
      if(typeof e.date!=='string'||!/^\d{4}-\d{2}-\d{2}$/.test(e.date)||!Number.isFinite(Date.parse(e.date+'T12:00:00Z'))||new Date(e.date+'T12:00:00Z').toISOString().slice(0,10)!==e.date)throw new Error('Fecha no válida en '+e.id+'.');
      return {id:e.id,stage:e.stage,title:str(e.title,'título de actuación',300),type:str(e.type,'tipo',100),date:e.date,person:str(e.person||'','persona',300,true),folio:str(e.folio||'Sin folio','folio',200),status:['Registrado','Por revisar','Admitido'].includes(e.status)?e.status:'Registrado',summary:str(e.summary||'','resumen',10000,true),excerpt:str(e.excerpt||'','extracto',10000,true),fullText:strings(e.fullText||[],'texto completo',1000),issues:strings(e.issues||[],'temas',40),relatedIds:strings(e.relatedIds||[],'relaciones',100)};
    });
    clean.events.forEach(function(e){e.relatedIds.forEach(function(id){if(!used.has(id)||id===e.id)throw new Error('Referencia no válida en '+e.id+': '+id+'.');});});
    const hearingIds=new Set();
    clean.hearing=value.hearing.map(function(h){identifier(h.id,'guion');if(hearingIds.has(h.id))throw new Error('Bloque de guion repetido.');hearingIds.add(h.id);const refs=strings(h.eventIds||[],'fuentes de guion',100);refs.forEach(function(id){if(!used.has(id))throw new Error('El guion apunta a una actuación que no existe: '+id+'.');});return {id:h.id,title:str(h.title,'título del guion',300),subtitle:str(h.subtitle||'','subtítulo del guion',1000,true),speakerNotes:strings(h.speakerNotes||[],'guion',200),questions:strings(h.questions||[],'preguntas',200),eventIds:refs};});
    if(value.notes&&typeof value.notes==='object'&&!Array.isArray(value.notes)){Object.entries(value.notes).forEach(function(pair){const k=pair[0],v=pair[1];if(k==='general'||used.has(k)||(k.startsWith('hearing:')&&hearingIds.has(k.slice(8))))clean.notes[k]=str(v,'nota',100000,true);});}
    clean.reviewed=(Array.isArray(value.reviewed)?value.reviewed:[]).filter(function(id){return used.has(id);});
    return clean;
  }
  try {
    data=validate(data);
    const activeId=localStorage.getItem(activeKey);
    const saved=localStorage.getItem(activeId&&/^[a-zA-Z0-9_-]{1,64}$/.test(activeId)?'expediente-visual:v1:'+activeId:storageKey());
    if(saved){const parsed=validate(JSON.parse(saved));if(parsed.updatedAt>=(data.updatedAt||''))data=parsed;}
  } catch(e) {
    storageOK=false;
    console.warn('No se pudo recuperar una copia local válida.',e.message);
  }
  data.notes=data.notes||{};
  data.reviewed=data.reviewed||[];
  function persist() {
    data.updatedAt=new Date().toISOString();
    try {localStorage.setItem(storageKey(),JSON.stringify(data));localStorage.setItem(activeKey,data.case.id);storageOK=true;return true;}
    catch(e){storageOK=false;return false;}
  }
  function openMenu(open) {
    $('sidebar').classList.toggle('mobile-open',open);
    $('mobile-backdrop').hidden=!open;
    $('mobile-backdrop').classList.toggle('open',open);
    $('mobile-menu').setAttribute('aria-expanded',String(open));
  }
  function navItem(label, hash, name, count, active) {
    return '<a class="nav-link" href="#'+hash+'"'+(active?' aria-current="page"':'')+'><span class="nav-icon">'+ico(name)+'</span><span>'+esc(label)+'</span>'+(typeof count==='number'?'<span class="nav-count">'+count+'</span>':'')+'</a>';
  }
  function renderNav(){
    let html=navItem('Vista general','resumen','home',null,state.page==='resumen');
    html+='<div class="nav-label">RECORRIDO PROCESAL</div>';
    data.stages.forEach(function(s){html+=navItem(s.label,'etapa/'+s.id,s.id==='juicio'?'hearing':'layers',data.events.filter(function(e){return e.stage===s.id;}).length,state.page==='etapa'&&state.stage===s.id);});
    html+='<div class="nav-label">MESA DE TRABAJO</div>';
    html+=navItem('Cronología','cronologia','time',null,state.page==='cronologia');
    html+=navItem('Actuaciones','documentos','file',null,state.page==='documentos');
    html+=navItem('Guion de audiencia','audiencia','hearing',null,state.page==='audiencia');
    html+=navItem('Mis notas','notas','note',Object.values(data.notes).filter(function(n){return n.trim();}).length,state.page==='notas');
    $('main-nav').innerHTML=html;
    $('sidebar-case-id').textContent=data.case.id;
    $('sidebar-case-title').textContent=data.case.title;
  }
  function heading(eyebrow,title,desc,actions){
    return '<div class="page-heading"><div><div class="eyebrow">'+esc(eyebrow)+'</div><h1>'+esc(title)+'</h1>'+(desc?'<p class="muted">'+esc(desc)+'</p>':'')+'</div>'+(actions?'<div class="heading-actions">'+actions+'</div>':'')+'</div>';
  }
  function demoPill(){return data.case.isDemo?'<span class="demo-pill"><span class="status-dot"></span>CASO FICTICIO · DEMOSTRACIÓN</span>':'<span class="demo-pill">EXPEDIENTE DE TRABAJO</span>';}
  function eventTag(e){return isReviewed(e.id)?tag('Revisado','green'):tag(e.status,e.status==='Por revisar'?'amber':e.status==='Admitido'?'green':'');}
  function eventCard(e,compact){
    return '<article class="'+(compact?'mini-event':'event-card')+'"><div class="event-date"><strong>'+esc(date(e.date,true))+'</strong><span>'+esc(e.date.slice(0,4))+'</span></div><div class="event-main"><div class="event-meta"><span>'+esc(stage(e.stage).label)+'</span><span aria-hidden="true">·</span><span>'+esc(e.type)+'</span></div><h3 class="event-title"><button type="button" class="text-button" data-action="read" data-id="'+esc(e.id)+'">'+esc(e.title)+'</button></h3>'+(!compact?'<p class="event-summary">'+esc(e.summary)+'</p>':'')+'<div class="event-meta"><span>'+esc(e.person)+'</span><span aria-hidden="true">·</span><span>Folios '+esc(e.folio)+'</span></div></div><div class="event-actions">'+eventTag(e)+button('Leer','read',e.id,'secondary small')+'</div></article>';
  }
  function stageCards(){
    return '<div class="stage-track">'+data.stages.map(function(s){
      const entries=data.events.filter(function(e){return e.stage===s.id;});const done=entries.filter(function(e){return isReviewed(e.id);}).length;
      return '<a class="stage-card '+(s.id==='juicio'?'active':'')+'" href="#etapa/'+s.id+'"><div class="stage-card-top"><span class="stage-marker">'+ico(s.id==='juicio'?'hearing':'layers')+'</span><span class="stage-count">'+entries.length+' actuaciones</span></div><h3>'+esc(s.label)+'</h3><p class="stage-desc">'+esc(s.description)+'</p><progress class="stage-progress" aria-hidden="true" value="'+done+'" max="'+Math.max(entries.length,1)+'"></progress><span class="stage-review">'+done+' de '+entries.length+' revisadas</span></a>';
    }).join('')+'</div>';
  }
  function overview(){
    const reviewed=data.events.filter(function(e){return isReviewed(e.id);}).length;
    return heading('MESA DEL CASO','Todo el expediente, a la vista.','Recorre sus etapas y vuelve a cada fuente cuando la necesites.',button('Preparar audiencia','hearing',null,'primary','hearing'))+
      '<section class="hero"><div class="hero-copy">'+demoPill()+'<h2 class="hero-title">'+esc(data.case.title)+'</h2><p>'+esc(data.case.summary)+'</p><div class="hero-facts"><div class="hero-fact"><span>EXPEDIENTE</span><strong>'+esc(data.case.id)+'</strong></div><div class="hero-fact"><span>PERSONAS VINCULADAS</span><strong>'+data.case.parties.length+' registros</strong></div><div class="hero-fact"><span>ORGANIZACIÓN</span><strong>'+data.stages.length+' etapas</strong></div></div></div><div class="hero-aside"><div class="hero-kicker">PREGUNTA CENTRAL</div><p>'+esc(data.case.centralQuestion||'Define la pregunta que guía la revisión del expediente.')+'</p><a href="#documentos" class="hero-link">Revisar las actuaciones '+ico('file')+'</a></div></section>'+
      '<section class="stats-grid" aria-label="Resumen del expediente">'+[
        ['file','Actuaciones',data.events.length,'Fuentes organizadas por etapa'],
        ['people','Personas',data.case.parties.length,'Vinculadas a las actuaciones'],
        ['check','Revisadas',reviewed,'Marcadas por ti'],
        ['note','Notas',Object.values(data.notes).filter(function(n){return n.trim();}).length,'En este navegador']
      ].map(function(s){return '<div class="stat"><span class="stat-icon">'+ico(s[0])+'</span><div><span class="stat-label">'+s[1]+'</span><strong class="stat-value">'+s[2]+'</strong><span class="stat-note">'+s[3]+'</span></div></div>';}).join('')+'</section>'+
      '<section><div class="section-heading"><div><h2>El recorrido del expediente</h2><p class="muted">Entra a una etapa para leer sus actuaciones.</p></div><a href="#cronologia" class="text-link">Ver cronología</a></div>'+stageCards()+'</section>'+
      '<div class="grid-two"><section class="panel"><div class="panel-header"><h2>Actuaciones de juicio oral</h2><a href="#etapa/juicio" class="text-link">Ver todas</a></div><div class="panel-body event-list">'+sorted(data.events.filter(function(e){return e.stage==='juicio';})).slice(0,3).map(function(e){return eventCard(e,true);}).join('')+'</div></section><section class="panel"><div class="panel-header"><h2>Puntos para revisar</h2>'+tag('Mesa de trabajo','amber')+'</div><div class="panel-body">'+(data.case.pending.length?data.case.pending.slice(0,3).map(function(t){return '<div class="pending-item"><span>'+ico('search')+'</span><p>'+esc(t)+'</p></div>';}).join(''):'<p class="muted">Agrega los puntos de revisión en tus notas.</p>')+'<a href="#notas" class="text-link">Abrir mis notas</a></div></section></div>';
  }
  function stagePage(){
    const s=stage(state.stage)||data.stages[0];const entries=sorted(data.events.filter(function(e){return e.stage===s.id;}));
    return heading('RECORRIDO PROCESAL',s.label,s.description,button('Agregar actuación','add',s.id,'secondary','plus')+(s.id==='juicio'?button('Abrir guion','hearing',null,'primary','hearing'):''))+
      '<div class="stage-pills">'+data.stages.map(function(t){return '<a href="#etapa/'+t.id+'" class="chip '+(s.id===t.id?'selected':'')+'">'+esc(t.label)+'</a>';}).join('')+'</div>'+
      '<div class="section-heading"><h2>'+entries.length+' actuaciones en esta etapa</h2><span class="muted">Orden cronológico</span></div><div class="event-list">'+(entries.length?entries.map(function(e){return eventCard(e,false);}).join(''):empty('Todavía no hay actuaciones','Agrega el primer documento de esta etapa.'))+'</div>';
  }
  function empty(title,desc){return '<div class="empty-state">'+ico('search')+'<h3>'+esc(title)+'</h3><p>'+esc(desc)+'</p></div>';}
  function timelinePage(){
    return heading('SECUENCIA DEL CASO','Cronología del expediente','Las fechas de las actuaciones, en una sola secuencia.',button('Imprimir vista','print',null,'secondary','printer'))+
      '<div class="filters"><label class="field"><span class="field-label">Etapa</span><select class="field-control" id="timeline-stage"><option value="">Todas las etapas</option>'+data.stages.map(function(s){return '<option value="'+s.id+'"'+(state.docStage===s.id?' selected':'')+'>'+esc(s.label)+'</option>';}).join('')+'</select></label><p class="muted">Selecciona una actuación para consultar su contenido.</p></div><div class="timeline">'+sorted(data.events.filter(function(e){return !state.docStage||e.stage===state.docStage;})).map(function(e){return '<article class="timeline-item"><div class="timeline-date"><strong>'+esc(date(e.date,true))+'</strong><span>'+e.date.slice(0,4)+'</span></div><div class="timeline-line"><span class="event-dot"></span></div><div class="timeline-body"><div class="event-meta">'+tag(stage(e.stage).label,e.stage==='juicio'?'green':'')+'<span>'+esc(e.id)+'</span></div><h3><button type="button" class="text-button" data-action="read" data-id="'+esc(e.id)+'">'+esc(e.title)+'</button></h3><p>'+esc(e.summary)+'</p><div class="record-footer"><span>Folios '+esc(e.folio)+'</span>'+button('Leer actuación','read',e.id,'secondary small')+'</div></div></article>';}).join('')+'</div>';
  }
  function recordsPage(){
    const types=Array.from(new Set(data.events.map(function(e){return e.type;}))).sort();
    const rows=sorted(data.events.filter(function(e){return (!state.docStage||e.stage===state.docStage)&&(!state.type||e.type===state.type);}));
    return heading('FUENTES DEL EXPEDIENTE','Actuaciones y documentos','Cada ficha conserva su referencia, contenido y vínculos.',button('Agregar actuación','add',state.docStage,'primary','plus'))+
      '<div class="filters"><label class="field"><span class="field-label">Etapa</span><select class="field-control" id="records-stage"><option value="">Todas las etapas</option>'+data.stages.map(function(s){return '<option value="'+s.id+'"'+(state.docStage===s.id?' selected':'')+'>'+esc(s.label)+'</option>';}).join('')+'</select></label><label class="field"><span class="field-label">Tipo de actuación</span><select class="field-control" id="records-type"><option value="">Todos los tipos</option>'+types.map(function(t){return '<option value="'+esc(t)+'"'+(state.type===t?' selected':'')+'>'+esc(t)+'</option>';}).join('')+'</select></label><span class="filter-count">'+rows.length+' resultados</span></div>'+
      '<div class="records-grid">'+(rows.length?rows.map(function(e){return '<article class="record-card"><div class="record-top"><span class="record-icon">'+ico('file')+'</span>'+eventTag(e)+'</div><div class="record-info"><span class="eyebrow">'+esc(stage(e.stage).label)+' · '+esc(e.id)+'</span><h3><button type="button" class="text-button" data-action="read" data-id="'+esc(e.id)+'">'+esc(e.title)+'</button></h3><p>'+esc(e.summary)+'</p><div class="event-meta">'+esc(e.person)+'</div></div><div class="record-footer"><span>'+esc(date(e.date,true))+' · Folios '+esc(e.folio)+'</span>'+button('Leer','read',e.id,'secondary small')+'</div></article>';}).join(''):empty('No hay coincidencias','Prueba con otra etapa o tipo de actuación.'))+'</div>';
  }
  function corpus(e){return [e.id,e.title,e.person,e.folio,e.type,e.summary,e.excerpt,stage(e.stage).label].concat(e.fullText,e.issues).join(' ');}
  function searchResults(q){
    const nq=norm(q).trim();if(!nq)return [];
    const stop=new Set(['que','quien','cual','como','donde','sobre','los','las','del','una','unos','unas','con','por','para','en','el','la','de','y']);
    const terms=nq.replace(/[¿?¡!,;:.]/g,' ').split(/\s+/).filter(function(t){return t&&!stop.has(t);});
    return data.events.map(function(e){const text=norm(corpus(e));const match=text.includes(nq)||terms.length&&terms.every(function(t){return text.includes(t);});let score=0;if(match){score=1+(norm(e.title).includes(nq)?8:0)+(norm(e.person).includes(nq)?10:0)+(norm(e.excerpt).includes(nq)?5:0);}return {e:e,score:score};}).filter(function(r){return r.score>0;}).sort(function(a,b){return b.score-a.score||a.e.date.localeCompare(b.e.date);}).map(function(r){return r.e;});
  }
  function searchPage(){
    return heading('CONSULTA DOCUMENTAL','Buscar en todo el expediente','Encuentra coincidencias en títulos, personas, folios y textos.')+
      '<form id="search-form" class="search-bar">'+ico('search')+'<input class="search-input" type="search" id="global-query" aria-label="Término o frase para buscar en todo el expediente" placeholder="Prueba con un nombre, una frase o un folio…" value="'+esc(state.query)+'" autocomplete="off"><button class="button primary" type="submit">Buscar</button></form>'+
      '<div class="search-suggestions"><span class="muted">Explora:</span>'+['Testigo A','visibilidad','19:55'].map(function(t){return '<button class="chip" type="button" data-action="suggest" data-query="'+esc(t)+'">'+esc(t)+'</button>';}).join('')+'</div><p class="notice-inline">Búsqueda por coincidencias de texto en todas las etapas. Cada resultado permite abrir su fuente.</p><div id="search-results"></div>';
  }
  function updateSearch(){
    const target=$('search-results');if(!target)return;
    if(!state.query.trim()){target.innerHTML=empty('¿Qué necesitas encontrar?','Escribe un término o una frase. También puedes buscar por persona o folio.');return;}
    const rows=searchResults(state.query);
    target.innerHTML='<div class="section-heading"><h2>'+rows.length+' '+(rows.length===1?'actuación encontrada':'actuaciones encontradas')+'</h2><span class="muted">Todas las etapas</span></div>'+ (rows.length?rows.map(function(e){
      const terms=norm(state.query).split(/\s+/);const text=e.fullText.find(function(p){return terms.some(function(t){return t.length>2&&norm(p).includes(t);});})||e.excerpt||e.summary;
      return '<article class="search-result"><div class="event-meta">'+tag(stage(e.stage).label)+'<span>'+esc(e.id)+'</span><span>Folios '+esc(e.folio)+'</span></div><h3><button type="button" class="text-button" data-action="read" data-id="'+esc(e.id)+'">'+esc(e.title)+'</button></h3><p>'+esc(text.length>400?text.slice(0,397)+'…':text)+'</p><div class="record-footer"><span>'+esc(e.person)+' · '+esc(date(e.date,true))+'</span>'+button('Abrir fuente','read',e.id,'secondary small')+'</div></article>';
    }).join(''):empty('No encontramos esa expresión','Prueba con menos palabras, el nombre de una persona o un folio. La búsqueda no genera respuestas de inteligencia artificial.'));
  }
  function noteEditor(key,label){
    return '<label class="field"><span class="field-label">'+esc(label)+'</span><textarea class="notes-area" data-note-key="'+esc(key)+'" rows="5" placeholder="Escribe aquí tus observaciones…">'+esc(data.notes[key]||'')+'</textarea></label><div class="save-state" data-save-key="'+esc(key)+'">'+(storageOK?'Notas en este navegador · incluidas al exportar':'Guardado local no disponible · exporta una copia para conservar tus notas')+'</div>';
  }
  function hearingPage(){
    const current=data.hearing.find(function(h){return h.id===state.hearing;})||data.hearing[0];
    if(!current)return heading('PREPARACIÓN DEL JUICIO','Guion de audiencia','Agrega bloques de guion al importar tu expediente.')+empty('Aún no hay guion','Puedes consultar las actuaciones de juicio oral desde el menú.');
    state.hearing=current.id;
    return heading('CENTRO DEL EXPEDIENTE','Guion de audiencia','Tus intervenciones y sus fuentes, en el mismo lugar.','<div class="font-controls" role="group" aria-label="Tamaño de lectura">'+button('A−','font-down',null,'secondary small')+button('A+','font-up',null,'secondary small')+'</div>'+button('Editar bloque','edit-hearing',current.id,'secondary','note')+button(state.focus?'Salir de modo audiencia':'Modo audiencia','focus',null,'secondary','focus')+button('Imprimir vista','print',null,'secondary','printer'))+
      (data.case.isDemo?'<div class="callout compact-callout"><strong>Guion ficticio de demostración.</strong><span>Las intervenciones ilustran la navegación y deben sustituirse por el contenido del caso.</span></div>':'')+
      '<div class="hearing-layout"><nav class="hearing-tabs" aria-label="Bloques de audiencia">'+data.hearing.map(function(h){return '<button type="button" class="hearing-tab '+(h.id===current.id?'active':'')+'" data-action="hearing-tab" data-id="'+esc(h.id)+'"'+(h.id===current.id?' aria-current="true"':'')+'><span>'+ico(h.id==='apertura'||h.id==='clausura'?'hearing':h.id==='declaraciones'?'people':'file')+'</span><span>'+esc(h.title)+'</span></button>';}).join('')+'<div class="hearing-side-note">'+ico('file')+'<p>Abre una fuente sin perder el bloque de lectura.</p></div></nav><section class="hearing-content"><div class="reading-block"><div class="reading-label">'+esc(current.subtitle)+'</div><h2>'+esc(current.title)+'</h2>'+current.speakerNotes.map(function(p){return '<p class="reading-note">'+esc(p)+'</p>';}).join('')+'</div><div class="grid-two hearing-support"><section class="panel"><div class="panel-header"><h3>Preguntas de apoyo</h3></div><div class="panel-body"><ul class="question-list">'+current.questions.map(function(q){return '<li>'+esc(q)+'</li>';}).join('')+'</ul></div></section><section class="panel"><div class="panel-header"><h3>Fuentes vinculadas</h3></div><div class="panel-body related-list">'+current.eventIds.map(function(id){const e=byId(id);return '<button type="button" class="reading-source" data-action="read" data-id="'+esc(id)+'">'+ico('file')+'<span><strong>'+esc(e.title)+'</strong><span>Folios '+esc(e.folio)+'</span></span></button>';}).join('')+'</div></section></div><section class="panel"><div class="panel-header"><h3>Notas para este bloque</h3></div><div class="panel-body">'+noteEditor('hearing:'+current.id,'Apuntes de audiencia')+'</div></section></section></div>';
  }
  function notesPage(){
    const other=Object.entries(data.notes).filter(function(p){return p[0]!=='general'&&p[1].trim();});
    return heading('MESA DE TRABAJO','Mis notas','Observaciones vinculadas al expediente y a sus fuentes.',button('Exportar copia','export',null,'secondary','download'))+
      '<section class="panel"><div class="panel-header"><h2>Notas generales del caso</h2></div><div class="panel-body">'+noteEditor('general','Lo que necesito recordar')+'</div></section><div class="section-heading"><h2>Notas vinculadas</h2><span class="muted">'+other.length+' '+(other.length===1?'nota':'notas')+'</span></div><div class="records-grid">'+(other.length?other.map(function(p){const hearing=p[0].startsWith('hearing:');const e=hearing?data.hearing.find(function(h){return h.id===p[0].slice(8);}):byId(p[0]);return '<article class="note-card"><span class="eyebrow">'+(hearing?'GUION DE AUDIENCIA':'ACTUACIÓN')+'</span><h3>'+esc(e?e.title:p[0])+'</h3><p>'+esc(p[1])+'</p>'+button('Abrir',hearing?'hearing-tab':'read',hearing?p[0].slice(8):p[0],'secondary small')+'</article>';}).join(''):empty('Tus notas acompañan a las fuentes','Abre una actuación o un bloque del guion para añadir una observación.'))+'</div>';
  }
  function render(){
    renderNav();
    const names={resumen:'Vista general',etapa:stage(state.stage)?stage(state.stage).label:'Etapas',cronologia:'Cronología',documentos:'Actuaciones',audiencia:'Guion de audiencia',notas:'Mis notas',buscar:'Búsqueda'};
    $('breadcrumb-title').textContent=names[state.page]||'Vista general';
    const views={resumen:overview,etapa:stagePage,cronologia:timelinePage,documentos:recordsPage,audiencia:hearingPage,notas:notesPage,buscar:searchPage};
    $('contenido').innerHTML=(views[state.page]||overview)();
    document.body.classList.toggle('focus-mode',state.focus&&state.page==='audiencia');
    $('app-footer').textContent=data.case.isDemo?'Expediente Visual · Demostración con información ficticia · No contiene documentos originales':'Expediente Visual · Datos en este navegador · Exporta una copia para conservar tu trabajo';
    if(state.page==='buscar')updateSearch();
  }
  function route(){
    const parts=location.hash.replace(/^#/,'').split('/');
    const valid=['resumen','etapa','cronologia','documentos','audiencia','notas','buscar'];
    state.page=valid.includes(parts[0])?parts[0]:'resumen';
    state.stage=stageIds.includes(parts[1])?parts[1]:'preliminar';
    if(state.page!=='audiencia')state.focus=false;
    openMenu(false);render();window.scrollTo({top:0,behavior:'auto'});
    if(state.page==='buscar')setTimeout(function(){if($('global-query'))$('global-query').focus();},20);
  }
  function navigate(page){if(location.hash==='#'+page){route();}else location.hash=page;}
  function openReader(id){
    const e=byId(id);if(!e)return;
    if(!state.reader)readerReturn=document.activeElement;
    state.reader=id;
    $('reader').innerHTML='<header class="drawer-header"><div><div class="eyebrow">'+esc(e.id)+' · '+esc(stage(e.stage).label)+'</div><h2 class="drawer-title" id="reader-title">'+esc(e.title)+'</h2></div><button type="button" class="icon-button" data-action="close-reader" aria-label="Cerrar actuación">'+ico('close')+'</button></header><div class="drawer-body"><div class="detail-grid">'+[['Fecha',date(e.date)],['Persona',e.person||'No indicada'],['Tipo',e.type],['Folios',e.folio]].map(function(p){return '<div><span class="detail-label">'+esc(p[0])+'</span><strong class="detail-value">'+esc(p[1])+'</strong></div>';}).join('')+'</div><div class="reading-label">'+(data.case.isDemo?'TEXTO FICTICIO DE DEMOSTRACIÓN':'TRANSCRIPCIÓN REGISTRADA')+'</div><section class="summary-box"><h3>Resumen de la actuación</h3><p>'+esc(e.summary)+'</p></section>'+(e.excerpt?'<blockquote class="text-quote">'+esc(e.excerpt)+'</blockquote>':'')+'<section class="document-text"><h3>Contenido de la fuente</h3>'+e.fullText.map(function(p){return '<p>'+esc(p)+'</p>';}).join('')+'</section><div class="tags-row">'+e.issues.map(function(t){return tag(t);}).join('')+'</div>'+(e.relatedIds.length?'<section class="reader-section"><h3>Actuaciones relacionadas</h3><div class="related-list">'+e.relatedIds.map(function(r){const x=byId(r);return '<button type="button" class="reading-source" data-action="read" data-id="'+esc(r)+'">'+ico('file')+'<span><strong>'+esc(x.title)+'</strong><span>'+esc(stage(x.stage).label)+' · '+esc(x.folio)+'</span></span></button>';}).join('')+'</div></section>':'')+'<section class="reader-section">'+noteEditor(e.id,'Mis notas sobre esta actuación')+'</section></div><footer class="drawer-footer"><button type="button" class="button '+(isReviewed(id)?'primary':'secondary')+'" data-action="review" data-id="'+esc(id)+'" aria-pressed="'+isReviewed(id)+'">'+ico('check')+(isReviewed(id)?'Revisada':'Marcar como revisada')+'</button>'+button('Descargar texto','text',id,'secondary small','download')+'</footer>';
    $('reader-overlay').hidden=false;$('reader-overlay').classList.add('open');$('reader').classList.add('open');document.body.classList.add('dialog-open');
    $('main').inert=true;$('sidebar').inert=true;
    $('reader').focus();
  }
  function closeReader(){
    $('reader-overlay').hidden=true;$('reader-overlay').classList.remove('open');$('reader').classList.remove('open');state.reader=null;
    $('main').inert=false;$('sidebar').inert=false;document.body.classList.remove('dialog-open');
    if(readerReturn&&readerReturn.isConnected)readerReturn.focus();else $('contenido').focus();
  }
  function showModal(title,body,actions){
    if($('modal-overlay').hidden)modalReturn=document.activeElement;
    $('modal').innerHTML='<header class="dialog-header"><h2 id="dialog-title">'+esc(title)+'</h2><button class="icon-button" type="button" data-action="close-modal" aria-label="Cerrar">'+ico('close')+'</button></header><div class="dialog-body">'+body+'</div><div class="dialog-actions">'+(actions===undefined?button('Cerrar','close-modal',null,'secondary'):actions)+'</div>';
    $('modal-overlay').hidden=false;$('modal-overlay').classList.add('open');document.body.classList.add('dialog-open');$('main').inert=true;$('sidebar').inert=true;
    $('modal').focus();
  }
  function closeModal(){
    $('modal-overlay').hidden=true;$('modal-overlay').classList.remove('open');pendingImport=null;
    if(!state.reader){$('main').inert=false;$('sidebar').inert=false;document.body.classList.remove('dialog-open');}
    if(modalReturn&&modalReturn.isConnected)modalReturn.focus();else $('contenido').focus();
  }
  function exportDialog(){
    showModal('Llévate tu expediente','<p>La copia incluye las actuaciones, el guion, tus notas y las marcas de revisión.</p><div class="export-options"><button class="export-option" data-action="export-html" type="button">'+ico('file')+'<span><strong>Descargar HTML</strong><span>Copia navegable del expediente.</span></span></button><a class="export-option" href="styles.css" target="_blank" rel="noopener">'+ico('file')+'<span><strong>Abrir styles.css</strong><span>Usa Guardar como en la nueva pestaña y coloca el CSS junto al HTML.</span></span></a><button class="export-option" data-action="export-json" type="button">'+ico('download')+'<span><strong>Copia de datos</strong><span>Archivo JSON para importar el expediente de nuevo.</span></span></button></div><p class="notice-inline">Las notas del navegador no se transfieren solas. Exporta una copia después de tus cambios.</p>');
  }
  function manageDialog(){
    showModal('Gestionar expediente','<p>Expediente abierto: <strong>'+esc(data.case.id)+' · '+esc(data.case.title)+'</strong>.</p><div class="export-options"><button type="button" class="export-option" data-action="choose-import">'+ico('file')+'<span><strong>Importar una copia</strong><span>Selecciona un archivo JSON exportado por esta aplicación.</span></span></button><button type="button" class="export-option" data-action="export">'+ico('download')+'<span><strong>Exportar mi avance</strong><span>Conserva los datos y las notas antes de cambiar de expediente.</span></span></button><button type="button" class="export-option" data-action="new-case">'+ico('plus')+'<span><strong>Comenzar un expediente vacío</strong><span>Registra los datos del caso y agrega sus actuaciones.</span></span></button></div><p class="notice-inline">Esta versión permite registrar textos e importar copias estructuradas. La extracción automática de PDF y la consulta con IA aún no están conectadas.</p>');
  }
  function download(content,name,type){const blob=new Blob([content],{type:type||'text/plain;charset=utf-8'});const a=document.createElement('a');const url=URL.createObjectURL(blob);a.href=url;a.download=name;document.body.appendChild(a);a.click();a.remove();setTimeout(function(){URL.revokeObjectURL(url);},30000);}
  function safeJSON(value){return JSON.stringify(value).replace(/</g,'\\u003c').replace(/>/g,'\\u003e').replace(/&/g,'\\u0026').replace(/\u2028/g,'\\u2028').replace(/\u2029/g,'\\u2029');}
  function exportHTML(){
    persist();
    const copy=document.documentElement.cloneNode(true);
    copy.removeAttribute('data-reading-size');
    copy.querySelector('#case-data').textContent=safeJSON(data);
    copy.querySelector('#contenido').innerHTML='';
    copy.querySelector('#main-nav').innerHTML='';
    copy.querySelector('#reader').innerHTML='';
    copy.querySelector('#modal').innerHTML='';
    copy.querySelector('#reader-overlay').hidden=true;
    copy.querySelector('#modal-overlay').hidden=true;
    copy.querySelector('#reader').classList.remove('open');
    copy.querySelector('#reader-overlay').classList.remove('open');
    copy.querySelector('#modal-overlay').classList.remove('open');
    copy.querySelector('#mobile-backdrop').hidden=true;
    copy.querySelector('#main').removeAttribute('inert');
    copy.querySelector('#sidebar').removeAttribute('inert');
    copy.querySelector('#sidebar').classList.remove('mobile-open');
    copy.querySelector('body').className='';
    copy.querySelector('#toast').className='toast';
    copy.querySelector('#toast').textContent='';
    download('<!doctype html>\n'+copy.outerHTML,'Expediente_'+data.case.id+'.html','text/html;charset=utf-8');
    toast('Copia HTML preparada. Guarda styles.css junto al HTML.');
  }
  function inputField(label,name,value,type,required){return '<label class="field"><span class="field-label">'+esc(label)+'</span><input class="field-control" name="'+name+'" type="'+(type||'text')+'" value="'+esc(value||'')+'"'+(required?' required':'')+'></label>';}
  function addDialog(stageId){
    const body='<p>Registra una actuación y pega su contenido. Podrás consultarla por etapa y desde el buscador.</p><form id="add-form"><div class="form-grid">'+inputField('Título','title','','text',true)+'<label class="field"><span class="field-label">Etapa</span><select class="field-control" name="stage">'+data.stages.map(function(s){return '<option value="'+s.id+'"'+(s.id===stageId?' selected':'')+'>'+esc(s.label)+'</option>';}).join('')+'</select></label>'+inputField('Fecha de la actuación','date','','date',true)+inputField('Tipo','type','Declaración','text',true)+inputField('Persona o entidad','person','','text',false)+inputField('Folio o referencia','folio','','text',false)+'</div><label class="field"><span class="field-label">Resumen</span><textarea class="field-control" rows="3" name="summary" required></textarea></label><label class="field"><span class="field-label">Texto de la fuente</span><textarea class="field-control" rows="6" name="fullText" required></textarea></label><p class="notice-inline">El texto se guardará en este navegador. Si trabajas sobre la demo, la actuación formará parte de ese caso ficticio.</p><p id="form-error" role="alert" class="form-error"></p><div class="dialog-actions">'+button('Cancelar','close-modal',null,'secondary')+'<button class="button primary" type="submit">Guardar actuación</button></div></form>';
    showModal('Agregar actuación',body,'');
  }
  function newCaseDialog(){
    showModal('Nuevo expediente','<p>Abre un expediente vacío. Tu caso actual permanece guardado en este navegador; exporta una copia si deseas conservarlo fuera de este equipo.</p><form id="new-case-form">'+inputField('Identificador (letras, números y guiones)','id','','text',true)+inputField('Nombre del caso','title','','text',true)+'<label class="field"><span class="field-label">Resumen del caso</span><textarea name="summary" class="field-control" rows="3"></textarea></label>'+inputField('Pregunta central de revisión','question','','text',false)+'<p id="form-error" role="alert" class="form-error"></p><div class="dialog-actions">'+button('Cancelar','close-modal',null,'secondary')+'<button type="submit" class="button primary">Crear expediente</button></div></form>','');
  }
  function acceptImported(value){
    persist();data=validate(value);state.query='';state.docStage='';state.type='';state.hearing=data.hearing[0]?data.hearing[0].id:'apertura';const ok=persist();closeModal();navigate('resumen');toast(ok?'Expediente cargado. Las notas y referencias se conservaron.':'Expediente abierto en memoria. Exporta una copia para conservarlo.',!ok);
  }
  function editHearingDialog(id){
    const h=data.hearing.find(function(b){return b.id===id;});if(!h)return;
    showModal('Editar '+h.title,'<form id="hearing-form" data-block-id="'+esc(id)+'"><label class="field"><span class="field-label">Guion de intervención</span><textarea class="field-control" rows="8" name="speakerNotes" placeholder="Separa cada párrafo con una línea en blanco.">'+esc(h.speakerNotes.join('\n\n'))+'</textarea></label><label class="field"><span class="field-label">Preguntas de apoyo (una por línea)</span><textarea class="field-control" rows="4" name="questions">'+esc(h.questions.join('\n'))+'</textarea></label><fieldset class="source-picker"><legend>Fuentes para consultar durante la intervención</legend>'+sorted(data.events).map(function(e){return '<label><input type="checkbox" name="sources" value="'+esc(e.id)+'"'+(h.eventIds.includes(e.id)?' checked':'')+'><span>'+esc(e.id)+' · '+esc(e.title)+'</span></label>';}).join('')+'</fieldset><p id="form-error" class="form-error" role="alert"></p><div class="dialog-actions">'+button('Cancelar','close-modal',null,'secondary')+'<button type="submit" class="button primary">Guardar bloque</button></div></form>','');
  }
  document.addEventListener('click',function(event){
    const el=event.target.closest('[data-action]');if(!el)return;
    const a=el.dataset.action,id=el.dataset.id;
    if(a==='read')openReader(id);
    else if(a==='close-reader')closeReader();
    else if(a==='close-modal')closeModal();
    else if(a==='search')navigate('buscar');
    else if(a==='hearing')navigate('audiencia');
    else if(a==='hearing-tab'){state.hearing=id;if(state.page==='audiencia')render();else navigate('audiencia');}
    else if(a==='focus'){state.focus=!state.focus;render();}
    else if(a==='font-up'||a==='font-down'){state.font=Math.min(28,Math.max(16,state.font+(a==='font-up'?2:-2)));document.documentElement.dataset.readingSize=state.font;}
    else if(a==='print')window.print();
    else if(a==='manage')manageDialog();
    else if(a==='export')exportDialog();
    else if(a==='export-html')exportHTML();
    else if(a==='export-json'){persist();download(JSON.stringify(data,null,2),'Expediente_'+data.case.id+'.json','application/json;charset=utf-8');closeModal();toast('Copia de datos preparada.');}
    else if(a==='choose-import'){$('import-file').value='';$('import-file').click();}
    else if(a==='confirm-import'&&pendingImport){const value=pendingImport;acceptImported(value);}
    else if(a==='new-case')newCaseDialog();
    else if(a==='edit-hearing')editHearingDialog(id);
    else if(a==='add')addDialog(id);
    else if(a==='suggest'){state.query=el.dataset.query;$('global-query').value=state.query;updateSearch();}
    else if(a==='review'){data.reviewed=isReviewed(id)?data.reviewed.filter(function(x){return x!==id;}):data.reviewed.concat(id);const ok=persist();const scroll=$('reader').querySelector('.drawer-body').scrollTop;render();openReader(id);$('reader').querySelector('.drawer-body').scrollTop=scroll;if(!ok)toast('La marca está en memoria. Exporta una copia para conservarla.',true);}
    else if(a==='text'){const e=byId(id);download([data.case.isDemo?'DOCUMENTO FICTICIO DE DEMOSTRACIÓN':'TRANSCRIPCIÓN REGISTRADA',data.case.id,e.id+' · '+e.title,'Fecha: '+e.date,'Folios: '+e.folio,'Persona: '+e.person,'',e.fullText.join('\n\n')].join('\n'),data.case.id+'_'+e.id+'.txt');}
  });
  document.addEventListener('input',function(event){
    const el=event.target;
    if(el.id==='global-query'){state.query=el.value;updateSearch();}
    if(el.dataset.noteKey){const k=el.dataset.noteKey;data.notes[k]=el.value;const ok=persist();document.querySelectorAll('[data-save-key]').forEach(function(s){if(s.dataset.saveKey===k)s.textContent=ok?'Guardado en este navegador · incluido al exportar':'No se pudo guardar en este navegador. Exporta una copia para conservar la nota.';});clearTimeout(noteTimer);noteTimer=setTimeout(renderNav,500);}
  });
  document.addEventListener('change',function(event){
    if(event.target.id==='records-stage'||event.target.id==='timeline-stage'){state.docStage=event.target.value;render();}
    if(event.target.id==='records-type'){state.type=event.target.value;render();}
  });
  document.addEventListener('submit',function(event){
    if(event.target.id==='search-form'){event.preventDefault();state.query=$('global-query').value;updateSearch();}
    if(event.target.id==='add-form'){
      event.preventDefault();const f=new FormData(event.target);let n=data.events.length+1;while(byId('ACT-'+String(n).padStart(3,'0')))n++;
      const e={id:'ACT-'+String(n).padStart(3,'0'),stage:String(f.get('stage')),title:String(f.get('title')).trim(),type:String(f.get('type')).trim(),date:String(f.get('date')),person:String(f.get('person')).trim(),folio:String(f.get('folio')).trim()||'Sin folio',status:'Por revisar',summary:String(f.get('summary')).trim(),excerpt:'',fullText:String(f.get('fullText')).trim().split(/\n\s*\n/),issues:[],relatedIds:[]};
      try{const next=validate(Object.assign({},data,{events:data.events.concat(e)}));data=next;const ok=persist();closeModal();render();openReader(e.id);toast(ok?'Actuación guardada.':'Actuación en memoria. Exporta una copia para conservarla.',!ok);}catch(err){$('form-error').textContent=err.message;}
    }
    if(event.target.id==='new-case-form'){
      event.preventDefault();const f=new FormData(event.target);
      try{const next=validate({case:{id:String(f.get('id')).trim(),title:String(f.get('title')).trim(),summary:String(f.get('summary')).trim(),centralQuestion:String(f.get('question')).trim(),isDemo:false,parties:[],milestones:[],pending:[]},stages:data.stages.map(function(s){return {id:s.id,label:s.label,description:'Actuaciones registradas en esta etapa.'};}),events:[],hearing:[{id:'apertura',title:'Alegato de apertura',subtitle:'Borrador de trabajo',speakerNotes:[],questions:[],eventIds:[]},{id:'declaraciones',title:'Declaraciones',subtitle:'Borrador de trabajo',speakerNotes:[],questions:[],eventIds:[]},{id:'pericias',title:'Pericias',subtitle:'Borrador de trabajo',speakerNotes:[],questions:[],eventIds:[]},{id:'documentales',title:'Prueba documental',subtitle:'Borrador de trabajo',speakerNotes:[],questions:[],eventIds:[]},{id:'clausura',title:'Alegato de clausura',subtitle:'Borrador de trabajo',speakerNotes:[],questions:[],eventIds:[]}],notes:{},reviewed:[]});
      if(next.case.id===data.case.id)throw new Error('Usa un identificador diferente al expediente abierto.');
      let exists=false;try{exists=!!localStorage.getItem('expediente-visual:v1:'+next.case.id);}catch(storageError){storageOK=false;}
      if(exists)throw new Error('Ya existe un expediente local con ese identificador. Usa otro.');
      acceptImported(next);}catch(err){$('form-error').textContent=err.message;}
    }
    if(event.target.id==='hearing-form'){
      event.preventDefault();const f=new FormData(event.target);const id=event.target.dataset.blockId;
      try{const updated=data.hearing.map(function(h){return h.id!==id?h:Object.assign({},h,{speakerNotes:String(f.get('speakerNotes')).trim().split(/\n\s*\n/).filter(Boolean),questions:String(f.get('questions')).split('\n').map(function(q){return q.trim();}).filter(Boolean),eventIds:f.getAll('sources').map(String)});});data=validate(Object.assign({},data,{hearing:updated}));const ok=persist();closeModal();render();toast(ok?'Guion actualizado.':'Guion en memoria. Exporta una copia para conservarlo.',!ok);}catch(err){$('form-error').textContent=err.message;}
    }
  });
  $('import-file').addEventListener('change',async function(event){
    const file=event.target.files[0];if(!file)return;
    try{if(file.size>5*1024*1024)throw new Error('La copia supera el límite de 5 MB.');const incoming=validate(JSON.parse(await file.text()));pendingImport=incoming;showModal('Confirmar importación','<p>Vas a abrir <strong>'+esc(incoming.case.title)+'</strong> ('+esc(incoming.case.id)+').</p><div class="callout"><p>'+incoming.events.length+' actuaciones · '+incoming.hearing.length+' bloques de audiencia · '+Object.values(incoming.notes).filter(function(n){return n.trim();}).length+' notas.</p></div><p>El expediente abierto será sustituido por esta copia. Exporta primero tu avance si quieres conservar ambas versiones.</p>',button('Cancelar','close-modal',null,'secondary')+button('Importar expediente','confirm-import',null,'primary'));pendingImport=incoming;}
    catch(err){toast('No se importó el archivo. '+(err instanceof SyntaxError?'El JSON no es válido.':err.message),true);}
  });
  $('mobile-menu').addEventListener('click',function(){openMenu(!$('sidebar').classList.contains('mobile-open'));});
  $('mobile-backdrop').addEventListener('click',function(){openMenu(false);});
  $('reader-overlay').addEventListener('click',function(e){if(e.target===$('reader-overlay'))closeReader();});
  $('modal-overlay').addEventListener('click',function(e){if(e.target===$('modal-overlay'))closeModal();});
  document.addEventListener('keydown',function(e){
    const modal=!$('modal-overlay').hidden?$('modal'):!$('reader-overlay').hidden?$('reader'):null;
    if(e.key==='Escape'){if(!$('modal-overlay').hidden)closeModal();else if(state.reader)closeReader();else if(state.focus){state.focus=false;render();}else openMenu(false);}
    if(e.key==='/'&&!modal&&!['INPUT','TEXTAREA','SELECT'].includes(document.activeElement.tagName)){e.preventDefault();navigate('buscar');}
    if(e.key==='Tab'&&modal){const all=Array.from(modal.querySelectorAll('button,a[href],input,textarea,select,[tabindex="0"]')).filter(function(x){return !x.disabled&&x.offsetParent!==null;});const first=all[0],last=all[all.length-1];if(!first){e.preventDefault();return;}if(e.shiftKey&&(document.activeElement===first||document.activeElement===modal)){e.preventDefault();last.focus();}else if(!e.shiftKey&&(document.activeElement===last||document.activeElement===modal)){e.preventDefault();first.focus();}}
  });
  window.addEventListener('hashchange',route);
  route();
}());
