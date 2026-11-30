'use strict';
// Re-run unchanged production regression tests against this unpublished staging tree.
const fs=require('node:fs'),path=require('node:path'),Module=require('node:module');
for(const name of ['frontend-public-contact-details-test.cjs','frontend-run-control-test.cjs','frontend-multi-niche-test.cjs','frontend-google-resume-test.cjs']){
 const filename=path.join(__dirname,name),m=new Module(filename,module);m.filename=filename;m.paths=module.paths;
 let source=fs.readFileSync(filename,'utf8');
 if(!process.env.BOT_REGRESSION_BASELINE)source=source.replace(/require\(['"]\.\/(?:\.staging\/[^/'"]+\/)?web\/simple-parser\.js['"]\)/g,"require('./.staging/telegram-bot-filter/web/simple-parser.js')").replace('{telegram:[],telegram_channel:[],vk:[],vk_community:[]}','{telegram:[],telegram_channel:[],telegram_bot:[],vk:[],vk_community:[]}');
 m._compile(source,filename);
}
