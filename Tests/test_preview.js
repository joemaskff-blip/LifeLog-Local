/* Minimal DOM for testing the actual search script in the generated sample in Node. */
const fs=require('fs'),vm=require('vm'),assert=require('assert')
const path=require('path'),cp=require('child_process')
const demo=cp.execFileSync('python3',['-B',path.join(__dirname,'make_demo.py')],{encoding:'utf8'}).trim()
const page=fs.readFileSync(path.join(demo,'Timeline.html'),'utf8')
const rows=[...page.matchAll(/<article data-type="(\w+)">([\s\S]+?)<\/article>/g)].map(x=>({dataset:{type:x[1]},textContent:x[2].replace(/<[^>]+>/g,'')}))
const objects={input:{},select:{},'#hint':{}}
for(const obj of Object.values(objects)){obj.value='';obj.addEventListener=(event,fn)=>{obj[event]=fn}}
const document={querySelector:s=>objects[s],querySelectorAll:s=>rows}
vm.runInNewContext(page.match(/<script>([\s\S]+?)<\/script>/)[1],{document})
function check(key,type,total){
    objects.input.value=key;objects.select.value=type;objects.select.change();objects.input.input()
    assert.strictEqual(rows.filter(x=>!x.hidden).length,total)
}
check('','',18);check('','open',8);check('五分钟','',1);check('五分钟','close',0);check('','share',1);check('','',18)
check('位置   五分钟','note',1);check('文章 五分钟','',0);check('阅读 example.org','share',1)
console.log('PASS · search and filters on 18 simulated entries')
