/* Student identity is issued by the server; no student ID is trusted from browser storage. */
window.studentPortal = {student: null, required: true};
window.studentPortal.ready = new Promise(async (resolve, reject) => {
  const gate = document.getElementById('studentLogin');
  const form = document.getElementById('studentLoginForm');
  const error = document.getElementById('loginError');
  const button = form.querySelector('button');
  function enter(student) {
    window.studentPortal.student = student;
    document.body.classList.remove('portal-loading');
    gate.hidden = true;
    if (student) {
      document.body.classList.add('student-session');
      const fields = {studentName: student.name, studentNumber: student.student_number,
        studentYear: ['','الأولى','الثانية','الثالثة','الرابعة'][student.study_year],
        studentDepartment: student.department, studentGpa: Number(student.cgpa).toFixed(2),
        studentCredits: student.max_credits + ' ساعة'};
      Object.entries(fields).forEach(([id, value]) => document.getElementById(id).textContent = value);
      document.getElementById('studentPolicy').textContent = `الترم ${student.term} · الـGPA من كشفك، واجتياز المواد السابقة مُحاكى للتجربة. التسجيل بعد السداد الكامل، وبحد أقصى ${student.max_courses} مواد و${student.max_credits} ساعة.`;
      document.getElementById('studentOverview').hidden = false;
      document.getElementById('studentLogout').hidden = false;
      document.getElementById('studentPasswordChange').hidden = false;
    }
    resolve();
  }
  const passwordForm=document.getElementById('passwordForm');
  function changeGate() {document.body.classList.add('portal-loading');gate.hidden=false;form.hidden=true;passwordForm.hidden=false;document.getElementById('currentPassword').focus();}
  document.getElementById('studentPasswordChange').onclick=changeGate;
  document.getElementById('passwordBack').onclick=async()=>{const r=await fetch('/api/auth/logout',{method:'POST'});if(r.ok)location.reload();};
  passwordForm.onsubmit=async event=>{
    event.preventDefault();const error=document.getElementById('passwordError');error.textContent='';
    const next=document.getElementById('newPassword').value;
    if(next!==document.getElementById('confirmPassword').value){error.textContent='كلمتا المرور غير متطابقتين.';return;}
    const button=event.submitter;button.disabled=true;
    try {const response=await fetch('/api/auth/password',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({current_password:document.getElementById('currentPassword').value,new_password:next})});const data=await response.json();if(!response.ok)throw Error(data.error||'تعذر الحفظ.');passwordForm.reset();location.reload();}catch(e){error.textContent=e.message;}finally{button.disabled=false;}
  };
  form.addEventListener('submit', async event => {
    event.preventDefault();
    error.textContent = ''; button.disabled = true;
    try {
      const response = await fetch('/api/auth/login', {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({student_number: document.getElementById('loginStudentNumber').value.trim(),password:document.getElementById('loginPassword').value})});
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || 'تعذّر تسجيل الدخول. حاول مرة أخرى.');
      document.getElementById('loginPassword').value='';
      if(data.password_change_required) changeGate(); else enter(data.student);
    } catch (err) { error.textContent = err.message; }
    finally { button.disabled = false; }
  });
  document.getElementById('studentLogout').addEventListener('click', async () => {
    try {
      const response = await fetch('/api/auth/logout', {method: 'POST'});
      if (!response.ok) throw new Error();
      location.reload();
    } catch { alert('تعذّر تسجيل الخروج. حاول مرة أخرى.'); }
  });
  try {
    const response = await fetch('/api/auth/me', {cache: 'no-store'});
    if (!response.ok) throw new Error('تعذّر الاتصال بالخادم. حدّث الصفحة للمحاولة مرة أخرى.');
    const data = await response.json();
    window.studentPortal.required = data.required;
    if(data.password_change_required) changeGate();
    else if (data.student || !data.required) enter(data.student);
    else { gate.hidden = false; document.getElementById('loginStudentNumber').focus({preventScroll: true}); }
  } catch (err) { gate.hidden = false; error.textContent = err.message; }
});
