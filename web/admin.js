(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const majors = {COMMON:'مشترك',AI:'الذكاء الاصطناعي',SEC:'الأمن السيبراني',BIO:'المعلوماتية الحيوية'};
  let section='students', page=1, requestVersion=0, detailVersion=0, editorVersion=0;
  const number = n => new Intl.NumberFormat('ar-EG').format(n);
  const money = n => number(n) + ' جنيه تجريبي';
  function node(tag, text) { const el=document.createElement(tag); if(text!=null) el.textContent=String(text); return el; }
  function error(message='') { $('error').textContent=message; $('error').hidden=!message; }
  function signedIn(on) { $('login').hidden=on; $('dashboard').hidden=!on; $('logout').hidden=!on; if(!on) { $('editSuccess').hidden=true; editorVersion++; $('editor').close(); requestVersion++; detailVersion++; $('metrics').replaceChildren(); $('results').replaceChildren(); $('studentDetail').replaceChildren(); $('studentDetail').hidden=true; } }
  async function api(path, body) {
    const res=await fetch('/api/admin/'+path, {method:body===undefined?'GET':'POST', cache:'no-store', headers:body===undefined?{}:{'Content-Type':'application/json'}, body:body===undefined?undefined:JSON.stringify(body)});
    const data=await res.json();
    if(!res.ok) { if(res.status===401) signedIn(false); throw Error(typeof data.detail==='string'?data.detail:'تعذر تحميل البيانات. حاول مرة أخرى.'); }
    return data;
  }
  function table(headings, rows) {
    const wrap=node('div'); wrap.className='table-wrap';
    const t=node('table'), head=node('thead'), tr=node('tr');
    headings.forEach(h=>tr.append(node('th',h))); head.append(tr); t.append(head);
    const body=node('tbody'); rows.forEach(row=>{ const r=node('tr'); row.forEach(value=>{const cell=node('td'); cell.append(value instanceof Node?value:node('span',value));r.append(cell);});body.append(r);});t.append(body);wrap.append(t);return wrap;
  }
  async function overview() {
    const d=await api('overview'); $('metrics').replaceChildren();
    for(const [key,label] of [['students','الطلبة'],['paid','مسددون بالكامل'],['unpaid','لم يكملوا السداد'],['registered','لديهم تسجيل'],['courses','مواد مطروحة']]) {
      const card=node('div');card.className='metric';card.append(node('span',label),node('strong',number(d[key])));$('metrics').append(card);
    }
  }
  async function load() {
    const version=++requestVersion, selected=section;
    $('prev').disabled=true;$('next').disabled=true;error();
    const params=new URLSearchParams({q:$('query').value.trim(),page:String(page)});
    if(selected==='students') {params.set('year',$('year').value);params.set('track',$('track').value);}
    try {
      const d=await api(selected+'?'+params);
      if(version!==requestVersion) return;
      $('results').replaceChildren();
      if(!d.items.length) {const p=node('p','لا توجد نتائج مطابقة.');p.className='empty';$('results').append(p);}
      else if(selected==='students') {
        $('results').append(table(['الرقم الجامعي','الاسم','السنة / الترم','القسم','GPA','المتبقي','الملف'],d.items.map(s=>{
          const b=node('button','عرض الملف');b.setAttribute('aria-label','عرض ملف '+s.student_number);b.addEventListener('click',()=>detail(s.student_number));
          return [s.student_number,s.name,s.study_year+' / '+s.term,majors[s.track],s.cgpa==null?'غير محدد':s.cgpa.toFixed(2),money(s.due),b];
        })));
      } else $('results').append(table(['الكود','المقرر','الساعات','المتطلبات','الحالة','تعديل'],d.items.map(c=>{const b=node('button','تعديل المادة');b.setAttribute('aria-label','تعديل المادة '+c.code);b.onclick=()=>editForm('courses',c.code);return [c.code,c.name,c.credits,c.prerequisites.join('، ')||'بدون',c.active?'مطروحة':'غير مطروحة',b];})));
      const pages=Math.max(1,Math.ceil(d.total/d.page_size));
      $('pageInfo').textContent=`صفحة ${number(page)} من ${number(pages)} · ${number(d.total)} نتيجة`;
      $('prev').disabled=page<=1;$('next').disabled=page>=pages;
    } catch(e) { if(version===requestVersion) error(e.message); }
  }
  async function detail(id) {
    const version=++detailVersion;
    try {
      const d=await api('students/'+encodeURIComponent(id));if(version!==detailVersion)return;
      const box=$('studentDetail');box.replaceChildren();box.hidden=false;
      const p=d.profile;
      const reset=node('button','إصدار / إعادة تعيين كلمة المرور');
      reset.onclick=()=>{
        const panel=node('div');panel.className='card';
        panel.append(node('p','سيتم إلغاء جلسات الطالب وكلمة مروره القديمة. سلّمه الكلمة المؤقتة بشكل خاص، وسيغيّرها أول دخول.'));
        const yes=node('button','تأكيد إصدار كلمة مؤقتة'), no=node('button','إلغاء');panel.append(yes,no);box.prepend(panel);reset.disabled=true;
        no.onclick=()=>{panel.remove();reset.disabled=false;};
        yes.onclick=async()=>{yes.disabled=true;try{const r=await api('students/'+encodeURIComponent(id)+'/password-reset',{});panel.replaceChildren(node('p','كلمة مؤقتة للطالب '+r.student_number+' — تظهر هنا مرة واحدة:'),node('code',r.temporary_password),node('p','لا تشاركها في مجموعة أو تضعها على GitHub.'));const close=node('button','تم تسليمها — إخفاء');close.onclick=()=>{panel.remove();reset.disabled=false;};panel.append(close);}catch(e){error(e.message);yes.disabled=false;}};
      };box.append(reset);
      const edit=node('button','تعديل بيانات الطالب');edit.onclick=()=>editForm('students',id);box.append(edit);
      box.append(node('h2',p.name),node('p',`الرقم ${p.student_number} · سنة ${p.study_year} / ترم ${p.term} · ${majors[p.track]} · GPA ${p.cgpa??'غير محدد'}`));
      box.append(node('p',`حد التسجيل: ${p.max_courses} مواد و${p.max_credits} ساعة · المتبقي من المصاريف: ${money(d.account.due/100)}`));
      box.append(node('h3',`الجدول المحفوظ · ${d.schedule.courses.length} مواد · ${d.schedule.credits} ساعة`));
      const days=['الأحد','الاثنين','الثلاثاء','الأربعاء','الخميس'];
      const clock=m=>String(Math.floor(m/60)).padStart(2,'0')+':'+String(m%60).padStart(2,'0');
      box.append(d.schedule.courses.length?table(['الكود','المادة','الساعات','المواعيد'],d.schedule.courses.map(c=>[c.code,c.name,c.credits,(c.section?.meetings||[]).map(m=>`${days[m.day]} ${clock(m.start)}–${clock(m.end)}`).join('؛ ')||'غير محددة'])):node('p','لا توجد مواد مسجلة في هذا الفصل.'));
      box.append(node('h3','إيصالات السداد التجريبية'));
      box.append(d.account.receipts.length?table(['مرجع الإيصال','المبلغ'],d.account.receipts.map(r=>['PAY-'+r[0],money(r[1]/100)])):node('p','لا توجد إيصالات لهذا الفصل.'));
      box.scrollIntoView({behavior:'smooth',block:'start'});
    } catch(e) { error(e.message); }
  }
  const labels={name:'الاسم',cgpa:'المعدل التراكمي GPA',study_year:'السنة الدراسية',term:'الفصل الدراسي',track:'القسم',passed_courses:'المواد المجتازة',credits:'الساعات',prerequisites:'المتطلبات السابقة',active:'طرح المادة'};
  function display(value) { return Array.isArray(value)?value.join('، ')||'بدون':typeof value==='boolean'?(value?'مطروحة':'غير مطروحة'):value==null?'غير محدد':majors[value]||String(value); }
  async function editForm(kind,key) {
    const generation=++editorVersion;
    try {
      const d=await api('edit/'+kind+'/'+encodeURIComponent(key));
      if(generation!==editorVersion)return;
      const dialog=$('editor'), box=$('editBody');box.replaceChildren();
      $('editTitle').textContent=(kind==='students'?'تعديل الطالب ':'تعديل المادة ')+key;
      const form=node('form'), fields=node('fieldset');fields.className='edit-fields';
      const inputs={}, student=kind==='students';
      const names=student?['name','cgpa','study_year','term','track','passed_courses']:['name','credits','prerequisites','active'];
      for(const key of names) {
        const label=node('label',labels[key]);
        let input;
        const options=key==='track'?majors:key==='study_year'?{1:'الأولى',2:'الثانية',3:'الثالثة',4:'الرابعة'}:key==='term'?{1:'الأول',2:'الثاني'}:key==='active'?{true:'مطروحة',false:'غير مطروحة'}:null;
        if(options) {input=node('select');for(const [value,text] of Object.entries(options)){const o=node('option',text);o.value=value;input.append(o);}}
        else {input=node('input');input.type=['cgpa','credits'].includes(key)?'number':'text';if(input.type==='number'){input.min=key==='cgpa'?'0':'0.01';input.max=key==='cgpa'?'4':'12';input.step='any';}if(key==='name'){input.required=true;input.maxLength=student?120:200;}if(key==='credits')input.required=true;}
        input.value=Array.isArray(d.record[key])?d.record[key].join(', '):d.record[key]??'';
        input.name=key;label.append(input);fields.append(label);inputs[key]=input;
      }
      if(student) {
        const tracks=()=>{const common=Number(inputs.study_year.value)<=2;inputs.track.disabled=common;if(common)inputs.track.value='COMMON';else if(inputs.track.value==='COMMON')inputs.track.value='AI';};
        inputs.study_year.onchange=tracks;tracks();
      }
      form.append(fields,node('p','أكواد المواد مفصولة بفاصلة أو مسافة. الرقم الجامعي وكود المقرر ثابتان.'));
      const notice=node('p',student?'تغيير السنة أو الترم أو القسم يتوقف عند وجود سداد أو تسجيل حالي.':'تعديل اسم المادة يخص الكتالوج والتسجيلات القادمة؛ السجلات السابقة تحتفظ بالاسم المحفوظ. الساعات والمتطلبات والطرح لا تتغير مع وجود تسجيلات قائمة.');
      form.append(notice);
      const feedback=node('p');feedback.setAttribute('role','alert');form.append(feedback);
      const review=node('div'), submit=node('button','مراجعة التغييرات');submit.className='primary';submit.type='submit';form.append(review,submit);
      box.append(form);dialog.showModal();
      form.onsubmit=async event=>{
        event.preventDefault();submit.disabled=true;feedback.textContent='';
        const changes={};for(const key of names){const value=inputs[key].value;changes[key]=['cgpa','credits','study_year','term'].includes(key)?(value===''?null:Number(value)):['passed_courses','prerequisites'].includes(key)?value.split(/[\s,،]+/).filter(Boolean):key==='active'?value==='true':value;}
        const payload={version:d.version,changes};
        try {
          const result=await api('edit/'+kind+'/'+encodeURIComponent(key)+'/preview',payload);
          if(generation!==editorVersion)return;
          fields.disabled=true;submit.hidden=true;review.replaceChildren(node('h3','راجع التغييرات قبل الحفظ'),table(['الحقل','قبل','بعد'],Object.entries(result.changes).map(([k,v])=>[labels[k],display(v.before),display(v.after)])),node('p','الحفظ يلغي معاينات الطلبات المعلقة المتأثرة، ويلزم تجهيزها من جديد.'));
          const save=node('button','تأكيد الحفظ'), back=node('button','رجوع للتعديل');save.type=back.type='button';save.className='primary';review.append(save,back);
          back.onclick=()=>{fields.disabled=false;submit.hidden=false;review.replaceChildren();};
          save.onclick=async()=>{save.disabled=back.disabled=true;feedback.textContent='';try{await api('edit/'+kind+'/'+encodeURIComponent(key)+'/save',payload);if(generation!==editorVersion)return;dialog.close();editorVersion++;await refresh();if(student)await detail(key);$('editSuccess').textContent='تم حفظ التعديلات بنجاح.';$('editSuccess').hidden=false;}catch(e){feedback.textContent=e.message;}finally{save.disabled=back.disabled=false;}};
        } catch(e) {feedback.textContent=e.message;} finally {submit.disabled=false;}
      };
    } catch(e) {error(e.message);}
  }
  $('editClose').onclick=()=>{$('editor').close();editorVersion++;};
  $('editor').addEventListener('cancel',()=>{editorVersion++;});
  async function refresh() {try { await overview(); await load(); } catch(e) { error(e.message); } }
  $('loginForm').addEventListener('submit',async e=>{e.preventDefault();const b=e.submitter;b.disabled=true;error();try{await api('login',{password:$('password').value});$('password').value='';signedIn(true);await refresh();}catch(err){error(err.message);}finally{b.disabled=false;}});
  $('logout').addEventListener('click',async()=>{try{await api('logout',{});signedIn(false);}catch(e){error(e.message);}});
  $('searchForm').addEventListener('submit',e=>{e.preventDefault();page=1;detailVersion++;$('studentDetail').hidden=true;load();});
  for(const name of ['students','courses']) $(name+'Tab').addEventListener('click',()=>{section=name;page=1;detailVersion++;$('studentDetail').hidden=true;for(const n of ['students','courses']){$(n+'Tab').classList.toggle('selected',n===name);$(n+'Tab').setAttribute('aria-pressed',String(n===name));}$('yearField').hidden=$('trackField').hidden=name==='courses';$('query').value='';$('query').placeholder=name==='students'?'اسم الطالب أو الرقم الجامعي':'اسم المادة أو كودها';load();});
  $('prev').addEventListener('click',()=>{page--;load();});$('next').addEventListener('click',()=>{page++;load();});$('refresh').addEventListener('click',refresh);
  api('me').then(d=>{$('setup').hidden=d.configured;$('loginForm').hidden=!d.configured;signedIn(d.authenticated);if(d.authenticated)refresh();}).catch(e=>error(e.message));
})();
