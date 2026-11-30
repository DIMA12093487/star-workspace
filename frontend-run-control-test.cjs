const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const ui=require('./web/simple-parser.js');
const job={id:'a'.repeat(32),kind:'maps',status:'cancelled',settings:{limit:10},results:[],summary:{reason:'cancelled'}};
test('one control switches stop/resume and respects eligibility and busy',()=>{
 const s={jobs:[job],current:job,busy:false};
 assert.deepEqual(ui.runControl(s),{mode:'resume',label:'Продолжить',disabled:false});
 const live={...job,status:'running'};
 assert.deepEqual(ui.runControl({...s,jobs:[live],current:live}),{mode:'stop',label:'Остановить',disabled:false});
 assert.equal(ui.runControl({...s,jobs:[{...live,status:'stopping'}]}).disabled,true);
 assert.equal(ui.runControl({...s,busy:true}).disabled,true);
 assert.equal(ui.runControl(s,false).disabled,true);
 assert.equal(ui.runControl({...s,current:{...job,status:'completed'}}).disabled,true);
 assert.equal(ui.runControl({...s,current:{...job,summary:{reason:'source_blocked'}}}).disabled,true);
 assert.equal(ui.runControl({jobs:[],current:null,busy:false}).disabled,true);
});
test('HTML has one stop/resume button, not a separate resume',()=>{
 const h=fs.readFileSync('web/simple-parser.html','utf8');
 assert.equal((h.match(/id="stop"/g)||[]).length,1);
 assert.equal((h.match(/id="resume"/g)||[]).length,0);
});
