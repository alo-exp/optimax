import test from 'node:test';
import assert from 'node:assert/strict';
import {mkdtemp,cp,readFile,rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join,dirname} from 'node:path';
import {fileURLToPath} from 'node:url';
import {execFileSync} from 'node:child_process';
import {parseHTML} from 'linkedom';
const site=dirname(dirname(fileURLToPath(import.meta.url)));
for(const deployed of ['https://optimax.alolabs.dev/','https://alo-exp.github.io/optimax/'])test('generated homepage and installation Help disclose bounded v0.2.0 live acceptance at '+deployed,async()=>{
 const root=await mkdtemp(join(tmpdir(),'optimax-live-copy-'));
 try{
  for(const name of ['build.js','src','content','public','package.json'])await cp(join(site,name),join(root,name),{recursive:true});
  execFileSync(process.execPath,['build.js'],{cwd:root,env:{...process.env,SITE_URL:deployed},stdio:'pipe'});
  for(const page of ['index.html','help/install-optimax/index.html']){
   const document=parseHTML(await readFile(join(root,'dist',page),'utf8')).document;
   const text=document.body.textContent.replace(/\s+/g,' ');
   assert.doesNotMatch(text,/Claude[^.]{0,100}(?:live acceptance (?:is |remains )?(?:pending|unverified|deferred)|static validation only)/i,page+' must retire stale pending claims');
   const proof=page==='index.html'?document.querySelector('#proof'):document.querySelector('#verify-before-relying-on-it');
   assert.ok(proof,page+' must contain its acceptance evidence section');
   const paragraphs=[...proof.querySelectorAll('p')].map(p=>p.textContent.replace(/\s+/g,' '));
   const codex=paragraphs.find(p=>p.includes('Codex CLI 0.167.0-alpha.4.1'));
   const claude=paragraphs.find(p=>p.includes('Claude Code 2.1.283'));
   assert.ok(codex,page+' must identify the tested Codex client in its proof');assert.ok(claude,page+' must identify the tested Claude client in its proof');
   for(const pattern of [/15 November 2026/,/v0\.2\.0/,/installed.*direct.*TDD/i,/effective helper model and effort.*unverified/i])assert.match(codex,pattern,page+' Codex paragraph must preserve scope: '+pattern);
   for(const pattern of [/15 November 2026/,/v0\.2\.0/,/exact-ZIP.*isolated.*direct Agent/i,/session-only.*--plugin-dir/i,/did not qualify marketplace installation or mapping/i])assert.match(claude,pattern,page+' Claude paragraph must preserve scope: '+pattern);
   assert.match(proof.textContent,/Ultra\/Ultracode.*parallel.*learning.*unverified/i,page+' proof must disclose untested capabilities');
   for(const [host,file]of [['Codex','CODEX-ACCEPTANCE.md'],['Claude','CLAUDE-ACCEPTANCE.md']])assert.ok([...proof.querySelectorAll('a')].some(a=>a.textContent.includes(host)&&a.getAttribute('href')==='https://github.com/alo-exp/optimax/blob/main/docs/'+file),page+' proof must link the '+host+' acceptance record');
   assert.doesNotMatch(text,/\/Users\/|\/private\/tmp\//,page+' must exclude private evidence paths');
  }
 }finally{await rm(root,{recursive:true,force:true});}
});
