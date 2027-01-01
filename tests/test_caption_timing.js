'use strict';
const assert=require('node:assert/strict');
const {validate, visualizerBars}=require('../static/captions.js');
const line=(start,end,words=[])=>({start,end,words});
assert.throws(()=>validate([line(185.54,3)],185.54),/start before/);
assert.throws(()=>validate([line(0,3,[line(185.54,94.27),line(94.27,3)])],185.54),/Word timings/);
assert.throws(()=>validate([line(0,3),line(2,4)],10),/overlap/);
assert.throws(()=>validate([line(0,3,[line(0,2),line(1,3)])],10),/Word timings/);
assert.throws(()=>validate([line(NaN,3)],10),/start before/);
assert.doesNotThrow(()=>validate([line(12.74,15.74,[line(12.74,14.24),line(14.24,15.74)])],185.54));
assert.doesNotThrow(()=>validate([line(0,3)],185.54));
assert.equal(visualizerBars([0.2,0.8,0.5],10,5,640,360,{visualizer_style:'spectrum',visualizer_position:'bottom'}).length,36);
assert.equal(visualizerBars([0.2,0.8,0.5],10,5,640,360,{visualizer_style:'waveform',visualizer_position:'center'}).length,48);
console.log('Caption timing regression checks passed.');
// Run the real editor script with no separately loaded timing helper.
const vm=require('node:vm'), fs=require('node:fs');
class Element {
    get options(){return this.children;}
    add(option){this.children.push(option);}
    set value(value){this._value=value;if(value==='')this.files=[];}
    get value(){return this._value;}
    constructor(){this.dataset={};this.children=[];this.style={setProperty(){}};this.value='';this.checked=false;this.type='text';this.clientWidth=600;this.clientHeight=380;this.currentTime=0;this.paused=true;this.parentElement={clientWidth:700};this.attrs={};this.classList={toggle(){},contains(){return false;}};}
    append(...items){this.children.push(...items);}
    replaceChildren(...items){this.children=items;}
    setAttribute(k,v){this.attrs[k]=v;}
    toggleAttribute(k,on){this.attrs[k]=on;}
    getAttribute(k){return this.attrs[k];}
    getContext(){return new Proxy({},{get:(kept,name)=>name in kept?kept[name]:()=>{}});}
    pause(){this.paused=true;}
    addEventListener(){ }
    removeEventListener(){ }
}
const nodes=new Map();
const element=id=>{if(!nodes.has(id))nodes.set(id,new Element());return nodes.get(id);};
let animation;
const requests=[];
const project={id:'test',revision:0,duration:185.5,width:1080,height:1920,state:'ready',status:'Ready',timing:'imported',peaks:[],exports:[],style:{font:'Verdana',size:5,color:'#ffffff',highlight:'#ffdc55',outline:2,position:65,background:false,karaoke:true},cues:[{start:30.52,end:32.53,text:'Slowly painting a yellow door',words:[]}]};
const ctx={document:{documentElement:{dataset:{}},body:{dataset:{},classList:{toggle(){},contains(){return false;}}},getElementById:element,querySelector:()=>({content:'test'}),querySelectorAll:()=>[],createElement:()=>new Element(),createElementNS:()=>new Element(),addEventListener(){}},window:{innerWidth:1200,addEventListener(){}},Event:class{constructor(t){this.type=t;}},requestAnimationFrame:fn=>{animation=fn;},setTimeout:()=>1,clearTimeout(){},setInterval(){},FormData:class{},Option:class{cloneNode(){return this;}},fetch:async(url,options)=>{requests.push({url,options});return {ok:true,json:async()=>url==='/api/captions'&&options?.method!=='POST'?[]:url==='/api/gallery'?[]:url.startsWith('/api/captions/translation-models')?{models:[],auto:{available:false}}:options?.method==='PUT'?{revision:1}:structuredClone(project)};},console};
vm.createContext(ctx);for(const script of ['i18n.js','captions_layers.js','captions_colour.js','captions_sound.js','captions_person.js','captions_curve.js','captions_crop.js','captions_framing.js','captions_player.js','captions_better.js','captions_layer_key.js','captions_titles.js','captions_drawing.js','captions_follow.js','captions_layer_editor.js','captions_colour_panel.js','captions_layout.js','captions_toolbar.js','captions_undo.js','captions.js'])vm.runInContext(fs.readFileSync(require.resolve('../static/'+script),'utf8'),ctx);
(async()=>{
    await new Promise(resolve=>setImmediate(resolve));
    element('projects').value='test';await element('projects').onchange();
    element('estimateWords').onclick();
    assert.equal(element('words').children.length,5);
    assert(!element('status').textContent.includes('not defined'));
    element('video').currentTime=30.6;animation();
    const spans=element('caption').children[0].children.filter(x=>typeof x==='object');
    assert.equal(spans[0].textContent,'Slowly');assert.equal(spans[0].style.color,'#ffdc55');
    element('video').currentTime=31.1;animation();
    const next=element('caption').children[0].children.filter(x=>typeof x==='object');
    assert.equal(next[1].textContent,'painting');assert.equal(next[1].style.color,'#ffdc55');
    assert.equal(next[0].style.color,undefined);
    // A word wider than the text area stands out equally far on both sides, as in the export.
    assert.equal(element('caption').children[0].style.margin,undefined);
    element('caption').scrollWidth=640;animation();
    assert.deepEqual([element('caption').children[0].style.display,element('caption').children[0].style.margin],['block','0 -20px']);
    element('caption').scrollWidth=600;animation();
    // A Chinese line gets its rows from the shared layout, as in the export. An English one is drawn right here.
    const laidOut=()=>requests.filter(x=>x.url.endsWith('/layout')).length,sungLine=project.cues[0],asSung=[sungLine.text,sungLine.words];
    assert.equal(laidOut(),0);
    Object.assign(project.cues.find(c=>c.start<=31.1&&c.end>31.1),{text:'你问我爱你有多深',words:[]});
    await element('projects').onchange();element('video').currentTime=31.1;animation();
    assert.equal(laidOut(),1);
    // A line with a translation never shows in another look, or another line's text, until its rows are here. They are asked for before it begins.
    {
        const usual=ctx.fetch,kept=[project.cues,project.style],held=[];let clock=Date.now()+1000;
        const lines=()=>element('caption').children.map(line=>[line.style.visibility==='hidden'?'':line.textContent||line.children.map(part=>part.textContent??part).join('')]).flat().filter(Boolean);
        const at=time=>{clock+=250;element('video').currentTime=time;animation();return lines();},settle=()=>new Promise(resolve=>setImmediate(resolve));
        ctx.performance={now:()=>clock};
        ctx.fetch=async(url,options)=>{
            if(!url.endsWith('/layout')) return usual(url,options);
            const {cue}=JSON.parse(options.body),row={x:540,y:1500,size:5,width:400,color:'#ffffff',alignment:'center',font:'Verdana',words:[]};
            await new Promise(resolve=>held.push([cue.text,resolve]));
            return {ok:true,json:async()=>({rows:[{...row,track:'original',text:cue.text},{...row,track:'translation',text:cue.text+' (en)'}]})};
        };
        project.style={...project.style,track_mode:'both',karaoke:false};
        project.cues=[[1,2,'one'],[2.5,3.5,'two'],[3.5,4.5,'three'],[8,9,'four'],[9,9.5,'five']].map(([start,end,text])=>({id:text,start,end,text,words:[]}));
        element('video').currentTime=0;await element('projects').onchange();
        assert.deepEqual(at(0),[]);
        assert.deepEqual(held.map(one=>one[0]),['one','two'],'the next lines are asked for in time');
        assert.deepEqual(at(1.01),[],'a line whose rows are not here yet is not drawn in a wrong place');
        held.splice(0).forEach(one=>one[1]());await settle();
        assert.deepEqual(at(1.1),['one','one (en)']);
        assert.deepEqual(at(2.2),[],'nothing in the gap');
        assert.deepEqual(at(2.5),['two','two (en)'],'right from its first picture');
        held.splice(0).forEach(one=>one[1]());await settle();
        assert.deepEqual(at(3.5),['three','three (en)']);
        // While the look of a line changes, it moves with it and does not disappear.
        const before=parseFloat(element('caption').children[0].style.top);
        element('position').value='75';element('position').oninput?.();element('position').onchange?.();
        assert.deepEqual(at(3.6),['three','three (en)']);
        assert.equal(held.filter(one=>one[0]==='three').length,1);
        assert.ok(Math.abs(parseFloat(element('caption').children[0].style.top)-before-10)<0.01);
        held.splice(0).forEach(one=>one[1]());await settle();
        // Words behind the person are a copy under the person. It goes away with its line too.
        const box=element('caption'),under=element('captionBehind'),person=element('stagePerson').hidden;
        Object.assign(box,{querySelectorAll:()=>[],cloneNode:()=>Object.assign(new Element(),{children:[...box.children],querySelectorAll:()=>[]}),getBoundingClientRect:()=>({})});
        project.style={...project.style,behind:true,track_mode:'original'};
        await element('projects').onchange();element('stagePerson').hidden=false;
        at(1.1);
        assert.equal(under.children[0].children.length,1);
        at(2.2);
        assert.equal(under.children[0]?.children.length||0,0,'no words stay under the person in the gap');
        element('stagePerson').hidden=person;
        [project.cues,project.style]=kept;ctx.fetch=usual;delete ctx.performance;
        await element('projects').onchange();
    }
    [sungLine.text,sungLine.words]=asSung;await element('projects').onchange();element('estimateWords').onclick();element('video').currentTime=31.1;animation();
    element('cumulative').checked=true;element('word_pop').checked=true;element('cumulative').onchange();element('word_pop').onchange();
    animation();
    const cum=element('caption').children[0].children.filter(x=>typeof x==='object');
    assert.equal(cum[0].style.color,'#ffdc55');
    assert.equal(cum[1].style.color,'#ffdc55');
    assert.equal(cum[1].style.transform,'scale(1.15)');
    assert.equal(cum[0].style.transform,undefined);
    element('word_box').checked=true;element('word_box').onchange();
    animation();
    const wb=element('caption').children[0].children.filter(x=>typeof x==='object');
    assert.equal(wb[1].style.backgroundColor,'#ffdc55');
    assert.equal(wb[1].style.color,'#090a0f');
    element('word_box').checked=false;element('word_box').onchange();
    const firstEnd=element('words').children[0].children[2];
    const shortened=Number(firstEnd.value)-.05;
    firstEnd.value=String(shortened);firstEnd.onchange();
    const firstBlock=element('wordLane').children[0];
    await firstBlock.onkeydown({key:'ArrowRight',preventDefault(){},stopPropagation(){}});
    assert.equal(element('words').children[0].children[1].value,'30.54');
    element('undo').onclick();
    assert.equal(element('words').children[0].children[1].value,'30.52');
    assert.equal(element('words').children[0].children[2].value,shortened.toFixed(2));
    element('video').currentTime=185.5;element('setStart').onclick();
    assert.match(element('status').textContent,/start before/);
    assert.equal(element('start').value,'30.52');
    element('karaokeLanguage').value='auto';
    await element('karaokeAll').onclick();
    const request=requests.find(x=>x.url.endsWith('/karaoke'));
    assert(request);const sent=JSON.parse(request.options.body);assert.equal(sent.language,'auto');assert.equal(sent.revision,1);assert.equal(sent.index,undefined);
    console.log('Actual Estimate button and moving karaoke highlight passed without an external helper.');
    const drafts=new Map();
    ctx.indexedDB={open(){const req={};setImmediate(()=>{
        req.result={close(){},transaction(){const tx={objectStore(){return {
            put(value,key){drafts.set(key,structuredClone(value));setImmediate(()=>tx.oncomplete());},
            get(key){const read={};setImmediate(()=>{read.result=structuredClone(drafts.get(key));read.onsuccess();});return read;}
        };}};return tx;}};req.onsuccess();
    });return req;}};
    ctx.DataTransfer=class{constructor(){this.files=[];this.items={add:f=>this.files.push(f)};}};
    element('compAudio').files=[{name:'pending.wav',size:100}];
    element('compClear').checked=true;
    project.id='other';element('projects').value='other';await element('projects').onchange();
    assert.equal(drafts.get('test').files.compAudio[0].name,'pending.wav');
    assert.equal(element('compAudio').files.length,0,'Switching projects must clear previous upload selections');
    assert.equal(element('compClear').checked,false);
    project.id='test';element('projects').value='test';await element('projects').onchange();
    assert.equal(element('compAudio').files[0].name,'pending.wav','Returning to a project restores its own upload draft');
    assert.equal(element('compClear').checked,true);
    assert.equal(drafts.get('other').files.compAudio.length,0,'Other project must not inherit upload files');
    element('compAudio').files=[{name:'oversized.wav',size:513*1024*1024}];
    element('projects').value='other';await element('projects').onchange();
    assert.match(element('status').textContent,/512 MB/);
    assert.equal(element('compAudio').files[0].name,'oversized.wav','Failed draft persistence must not discard pending files');
    element('compAudio').files=[{name:'pending.wav',size:100}];
    ctx.FormData.prototype.append=function(){};
    project.id='new-project';let chooser;ctx.window.chooseSavedFile=options=>{chooser=options;};element('openLibrary').onclick();assert.deepEqual([...chooser.types],['video']);await chooser.done({full_path:'test-source.mp4',name:'test-source.mp4'});
    assert.equal(element('compAudio').files.length,0,'Creating a project must clear previous upload selections');
    assert.equal(drafts.get('test').files.compAudio[0].name,'pending.wav');
    console.log('Upload draft project isolation and recovery passed.');
    project.translation_settings={model:'qwen3-4b-local',notes:'Song context',glossary:'Keep names'};
    element('projects').value=project.id;await element('projects').onchange();
    assert.equal(element('translationModel').value,'qwen3-4b','The legacy built-in translator id maps to its AI catalog id');
    project.translation_settings={};await element('projects').onchange();
    assert.equal(element('translationModel').value,'','Projects without a model must not inherit the previous selection');
    assert.equal(element('translationNotes').value,'');
    const localDrafts=new Map();
    ctx.localStorage={getItem:key=>localDrafts.get(key)||null,setItem:(key,value)=>localDrafts.set(key,value),removeItem:key=>localDrafts.delete(key)};
    project.source='before-render.mp4';
    project.studio={settings:{shape:'portrait',start:0,end:185.5,sequence:[]},assets:{audio:{file:'song.wav'}}};
    await element('projects').onchange();
    element('compAudio').files=[{name:'replacement.wav',size:100}];
    element('comp_color').value='#123456';
    project.state='busy';await element('applyComposition').onclick();
    assert([...localDrafts.keys()].some(key=>key.startsWith('creator-composition-')&&!key.startsWith('creator-composition-submission-')),'Render submission must retain settings');
    project.state='error';project.status='Simulated render failure';await element('projects').onchange();
    assert.equal(element('compAudio').files[0].name,'replacement.wav','Failed render keeps uploads for retry');
    assert([...localDrafts.keys()].some(key=>key.startsWith('creator-composition-')&&!key.startsWith('creator-composition-submission-')),'Failed render keeps settings for retry');
    project.state='busy';await element('applyComposition').onclick();
    project.state='ready';project.source='after-render.mp4';await element('projects').onchange();
    assert.equal(element('compAudio').files.length,0,'Successful render consumes pending uploads');
    assert(![...localDrafts.keys()].some(key=>key.startsWith('creator-composition-')&&!key.startsWith('creator-composition-submission-')),'Successful render retires settings draft');
    assert.equal(drafts.get(project.id).files.compAudio.length,0,'Successful render releases stored upload blobs');
    element('clearMusicBtn').onclick();
    assert.match(element('activeMusicBadge').textContent,/Music will be removed/);
    element('lyrics').value='Project A draft lyrics';element('lyrics').oninput();
    project.id='clean-project';element('projects').value='clean-project';await element('projects').onchange();
    assert.equal(element('activeMusicBadge').textContent,'No music added.','Switching projects must clear what was going to be removed');
    assert.equal(element('lyrics').value,'','Switching to project without lyrics draft must clear lyrics box');
    project.id='new-project';element('projects').value='new-project';await element('projects').onchange();
    assert.match(element('activeMusicBadge').textContent,/Music will be removed/,'Returning to a project brings back what was going to be removed');
    const asked=()=>requests.filter(x=>x.url.startsWith('/api/captions/translation-models')).length;
    const first=asked();assert(first>=1,'The translator is named next to the Translate button');
    element('openTranslatorBtn').onclick();
    await new Promise(resolve=>setImmediate(resolve));
    assert.equal(asked(),first,'Opening the options does not ask again for the same song and language');
    console.log('Composition success/failure draft lifecycle and lazy translation check passed.');
    {
        // The second check shows its suggestions and sends only the picked ones.
        const plain=ctx.fetch,kept=structuredClone(project),posted=[],entry=(text,locked=false)=>({text,source:'x',status:'approved',locked});
        project.style.translation_language='el';
        project.cues=[{id:'a',start:0,end:1,text:'Bring your coat',words:[],translations:{el:entry('Φέρτε το παλτό σας')}},{id:'b',start:1,end:2,text:'All night',words:[],translations:{el:entry('Δική μου',true)}},
            {id:'c',start:2,end:3,text:'Bring your coat',words:[],translations:{el:entry('Φέρτε το παλτό σας')}},{id:'d',start:3,end:4,text:'Hold me',words:[],translations:{el:entry('Κράτα με')}}];
        const fix=(ids,source,now,text)=>({ids,source,now,text,mistake:'grammar',reason:'Polite plural.'});
        project.translation_check={id:'k',language:'el',model:'Gemma 4 12B',checked:3,fixes:[fix(['a','c'],'Bring your coat','Φέρτε το παλτό σας','Φέρε το παλτό σου'),fix(['d'],'Hold me','Κράτησε με','Κράτα με σφιχτά')]};
        ctx.fetch=async(url,options)=>{
            if(url.includes('/translation-check/finish')){posted.push(JSON.parse(options.body));delete project.translation_check;}
            return url.includes('/translation-check?')?{ok:true,json:async()=>({model:'Gemma 4 12B'})}:plain(url,options);
        };
        const settle=async()=>{for(let i=0;i<30;i++)await new Promise(resolve=>setImmediate(resolve));};
        await element('projects').onchange();await settle();
        element('checkDialog').showModal=element('checkDialog').close=()=>{};
        assert.equal(element('checkTranslation').hidden,false);
        assert.equal(element('checkTranslation').textContent,'See 1 suggested fix','A line that changed after the check is not offered');
        await element('checkTranslation').onclick();await settle();
        const rows=element('checkRows').children;
        assert.equal(rows.length,1);
        assert.deepEqual(rows[0].children.slice(0,4).map(x=>x.textContent),['Bring your coat (×2)','Φέρτε το παλτό σας','Φέρε το παλτό σου','Grammar: Polite plural.']);
        assert.equal(element('checkDone').textContent,'Keep everything as it is');
        element('checkAll').onclick();assert.equal(element('checkDone').textContent,'Change 1 line');
        rows[0].children[4].children[0].onclick();assert.equal(element('checkDone').textContent,'Keep everything as it is');
        rows[0].children[4].children[1].onclick();
        // Closing the window, as a click outside does, forgets nothing that was picked.
        element('checkLater').onclick();await element('checkTranslation').onclick();await settle();
        assert.equal(element('checkDone').textContent,'Change 1 line');assert.equal(element('checkRows').children[0].className,'checkRow taken');
        await element('checkDone').onclick();await settle();
        assert.equal(element('status').textContent,'1 suggestion used. Undo brings the old line back.');
        assert.deepEqual(posted.map(x=>[x.id,x.accept]),[['k',[0]]]);
        assert.equal(element('checkTranslation').textContent,'Check with Gemma 4 12B');
        project.cues=project.cues.filter(c=>c.id==='b');await element('projects').onchange();await settle();
        assert.equal(element('checkTranslation').hidden,true,'Lines somebody wrote are not checked');
        ctx.fetch=plain;for(const key of Object.keys(project))delete project[key];Object.assign(project,kept);
        await element('projects').onchange();await settle();
        console.log('Second check of a translation passed.');
    }
    // A new video: the first answer has no studio yet, the finished one has the same source and a picture.
    const pending=()=>element('applyBar').hidden===false;
    const studio=project.studio;
    Object.assign(project,{id:'fresh-video',source:'original.mp4',state:'busy',style:{...project.style},cues:[],timing:'manual'});delete project.studio;
    await element('openLibrary').onclick();
    assert.equal(localDrafts.has('creator-sequence-fresh-video'),false,'Preparing a video must not save an empty clip list as an edit');
    project.state='ready';
    project.studio={...studio,settings:{...studio.settings,sequence:[]},assets:{audio:{file:'original.mp4',kind:'video'},background:{file:'original.mp4',kind:'video'}}};
    element('projects').value='fresh-video';await element('projects').onchange();
    assert.equal(element('status').textContent.includes('null'),false);
    assert.equal(pending(),false,'An untouched video must not say that a change is missing');
    // Version 1.1.0 left an empty draft behind for videos like this one.
    localDrafts.set('creator-sequence-fresh-video',JSON.stringify({source:'original.mp4',clips:[]}));
    project.id='elsewhere';element('projects').value='elsewhere';await element('projects').onchange();
    localDrafts.set('creator-sequence-fresh-video',JSON.stringify({source:'original.mp4',clips:[]}));
    project.id='fresh-video';element('projects').value='fresh-video';await element('projects').onchange();
    assert.equal(pending(),false,'An empty draft from an older version must not count as a change');
    // A real change is sent at once, without a button, and the picture is sent along with it.
    const posted={};ctx.FormData.prototype.append=(key,value)=>{posted[key]=value;};
    element('comp_brightness').value='0.2';project.arrangement='arr_1';project.studio.settings.brightness=.2;element('comp_brightness').onchange();
    for(let i=0;i<20;i++)await new Promise(resolve=>setImmediate(resolve));
    assert.equal(posted.clear_background,false,'A change must keep the picture');
    assert.equal(JSON.parse(posted.settings).brightness,.2);
    assert.equal(pending(),false,'The change is in, so nothing asks for it');
    assert.deepEqual(JSON.parse(posted.settings).sequence.map(c=>c.asset),['background']);
    console.log('Fresh video asks for nothing and keeps its picture.');
    // Words typed while a change of the clips is on its way: they are sent after it, on the clips as they were, and none is lost.
    {
        const settle=async()=>{for(let i=0;i<30;i++)await new Promise(resolve=>setImmediate(resolve));},plain=ctx.fetch,sent=[],held=[];
        const line={id:'cue_typing',start:0,end:1,text:'Before',words:[]},copyOf=value=>JSON.parse(JSON.stringify(value));
        Object.assign(project,{id:'typing',state:'ready',cues:[line],layers:[],style:{...project.style,size:5}});
        element('projects').value='typing';await element('projects').onchange();
        let form={},server=copyOf(project);
        ctx.FormData=class{constructor(){form={};}append(key,value){form[key]=value;}};
        ctx.fetch=async(url,options)=>{
            if(options?.method==='PUT')server=copyOf({...server,...JSON.parse(options.body),revision:server.revision+1});
            if(!url.endsWith('/composition'))return {ok:true,json:async()=>copyOf(server)};
            sent.push({...form});
            await new Promise(resolve=>held.push(resolve));
            const from=form.from?JSON.parse(form.from):null;
            if(from)Object.assign(server,{cues:from.cues.map(cue=>({...cue,start:cue.start+2,end:cue.end+2})),style:from.style});
            server=copyOf({...server,arrangement:'arr_'+sent.length,revision:server.revision+1});
            return {ok:true,json:async()=>copyOf(server)};
        };
        element('comp_brightness').value='0.3';element('comp_brightness').onchange();await settle();
        assert.equal(sent.length,1);
        element('text').value='Before and after';element('text').oninput();   // typed while the app works
        element('size').value='8';element('size').oninput();
        held.shift()();await settle();
        assert.equal(sent.length,2,'The app is told about them');
        const told=JSON.parse(sent[1].from);
        assert.deepEqual([told.cues[0].text,told.cues[0].start,told.style.size],['Before and after',0,8]);
        element('text').value='Before and after all';element('text').oninput();
        held.shift()();await settle();held.shift()();await settle();
        assert.equal(sent.length,3,'And once more, as long as something is new');
        element('projects').value='';  // what the page shows now
        assert.equal(element('text').value,'Before and after all');
        assert.equal(element('start').value,'2.00','The line stands where the new clips put it');
        // An edit in the very moment of the change is saved before it goes out.
        element('comp_brightness').value='0.1';element('comp_brightness').onchange();
        element('text').value='At once';element('text').oninput();await settle();
        held.splice(0).forEach(go=>go());await settle();held.splice(0).forEach(go=>go());await settle();
        assert.equal(element('text').value,'At once');
        ctx.fetch=plain;
        console.log('Words typed while the clips change are kept.');
    }
    // The line editor lives inside a caption row, so it must be moved out before that row is dropped.
    Object.assign(project,{id:'captioned',state:'ready',cues:[{start:0,end:1,text:'Open line',words:[]}]});
    element('projects').value='captioned';await element('projects').onchange();
    const list=element('cueList'),moved=[];
    list.contains=node=>node===element('selection');list.before=node=>moved.push(node);
    project.id='no-captions';project.cues=[];element('projects').value='no-captions';await element('projects').onchange();
    assert.deepEqual(moved,[element('selection')],'Opening a project without captions must keep the line editor on the page');
    console.log('Line editor survives switching projects.');
})().catch(e=>{console.error(e);process.exitCode=1;});

const {splitSequence, chunkCues, transformCuesText, closeGapsAndFixOverlaps, entranceScale}=require('../static/captions.js');
// Trimming a main clip by its ends.
{
    const {trimClip}=require('../static/captions.js');
    const one=(more={})=>({clips:[{asset:'background',duration:0,speed:1}],plan:[{index:0,start:0,duration:10}],at:0,start:0,end:10,total:10,soundLength:10,loop:false,rest:'last',kinds:['video'],owns:[true],...more});
    const values=({clips,start,end,moved,loop,rest})=>[clips.map(c=>[c.source_start||0,c.duration]),start,end,moved,loop?'repeats':rest];
    // Your own video: its sound starts later with it, and the video gets shorter.
    assert.deepEqual(values(trimClip({...one(),side:'start',delta:3})),[[[3,0]],3,10,3,'last']);
    assert.deepEqual(values(trimClip({...one(),side:'end',delta:-2})),[[[0,0]],0,8,-2,'last']);
    // Dragged back out, all of it is there again, and no more than there is.
    const trimmed=one({clips:[{asset:'background',duration:0,speed:1,source_start:3}],plan:[{index:0,start:0,duration:5}],start:3,end:8,total:5});
    assert.deepEqual(values(trimClip({...trimmed,side:'start',delta:-9})),[[[0,0]],0,8,-3,'last']);
    assert.deepEqual(values(trimClip({...trimmed,side:'end',delta:9})),[[[3,0]],3,10,2,'last']);
    // Something is always left.
    assert.equal(trimClip({...one(),side:'start',delta:50}).start,9.8);
    assert.equal(trimClip({...one(),side:'end',delta:-50}).end,.2);
    // A clip over a song never changes the song. At double speed a second of the timeline is two of the clip.
    const over=(more={})=>one({owns:[false],loop:true,...more});
    assert.deepEqual(values(trimClip({...over({clips:[{asset:'clip_a',duration:0,speed:2}]}),side:'start',delta:1.5})),[[[3,0]],0,10,1.5,'repeats'],'there is more of it, so it goes on to the end');
    // The time behind a clip that ends sooner stays open. A picture gets shorter from both ends.
    assert.deepEqual(values(trimClip({...over(),side:'end',delta:-4})),[[[0,6]],0,10,-4,'color']);
    assert.deepEqual(values(trimClip({...over({kinds:['image']}),side:'start',delta:4})),[[[0,6]],0,10,4,'color']);
    // Clips that are seen to repeat go on repeating.
    const twice=over({clips:[{asset:'clip_a',duration:5}],plan:[{index:0,start:0,duration:5},{index:0,start:5,duration:5}]});
    assert.deepEqual(values(trimClip({...twice,side:'end',delta:-1})),[[[0,4]],0,10,-1,'repeats']);
    // A clip is not longer than its file.
    const filled=over({loop:false,rest:'color',clips:[{asset:'clip_a',duration:3,source_start:1}],plan:[{index:0,start:0,duration:3}],lengths:[6]});
    assert.deepEqual(values(trimClip({...filled,side:'end',delta:9})),[[[1,5]],0,10,2,'color']);
    assert.deepEqual(values(trimClip({...filled,kinds:['image'],side:'end',delta:9})),[[[1,10]],0,10,7,'color']);
    // Two halves of your own video, and a clip between them that shares the time.
    const row={...one(),clips:[{asset:'background',duration:4},{asset:'clip_a',duration:0},{asset:'background',duration:3,source_start:7}],
        plan:[{index:0,start:0,duration:4},{index:1,start:4,duration:3},{index:2,start:7,duration:3}],kinds:['video','video','video'],owns:[true,false,true]};
    assert.deepEqual(values(trimClip({...row,side:'start',delta:1})),[[[1,3],[0,3],[7,3]],1,10,1,'last'],'the first takes the sound along, and the others keep their time');
    assert.deepEqual(values(trimClip({...row,at:2,side:'end',delta:-1})),[[[0,4],[0,3],[7,2]],0,9,-1,'last']);
    assert.deepEqual(values(trimClip({...row,at:1,side:'end',delta:-1})),[[[0,4],[0,2],[7,3]],0,10,-1,'color'],'in the middle the sound goes on underneath');
    assert.deepEqual(values(trimClip({...row,at:2,side:'start',delta:1})),[[[0,4],[0,3],[8,2]],0,10,1,'color']);
    assert.deepEqual(row.clips[0],{asset:'background',duration:4},'what it was given stays as it was');
}
// What a line needs from a person.
{
    const {lineNeed,wantsTranslation}=require('../static/captions.js');
    const line=(status,text='x',more={})=>({text:'a',translations:{en:{text,status}},...more}),bare={text:'a'},check={karaoke:{state:'review'}};
    assert.deepEqual([bare,line('approved',''),line('stale'),line('review'),line('approved')].map(c=>lineNeed(c,'en',true)),['missing','missing','old','unsure','']);
    assert.deepEqual([bare,line('stale')].map(c=>lineNeed(c,'en',false)),['',''],'a song without translations stays clean');
    assert.equal(lineNeed({...bare,...check},'en',false),'timing');
    assert.equal(lineNeed(line('stale','x',check),'en',true),'old','the words come first, then their time');
    assert.equal(wantsTranslation([bare,line('approved')],'en',{track_mode:'both'}),true);
    assert.equal(wantsTranslation([bare,line('approved')],'en',{track_mode:'original'}),false);
    assert.equal(wantsTranslation([bare,line('approved')],'el',{track_mode:'both'}),false,'only the language on the screen counts');
}
const split=splitSequence([{asset:'background',duration:2,speed:2,source_start:1}],6,3,true);
assert.equal(split.length,4);assert.equal(split[1].duration,1);assert.equal(split[2].source_start,3);
assert.equal(split.reduce((n,c)=>n+c.duration,0),6);
assert.throws(()=>splitSequence([{asset:'background',duration:1}],100,50.5,true),/100 clips/);

const originalCue={id:'original1',start:0,end:4,text:'Hello bright world',words:[{text:'Hello',start:0,end:1},{text:'bright',start:1.2,end:2},{text:'world',start:2.3,end:4}],translations:{en:{text:'Hello bright world',source:'old',status:'approved',locked:true}}};
const phraseParts=require('../static/captions.js').splitCaption(originalCue,2.1,'newpart1');
assert.equal(phraseParts[0].id,'original1');assert.equal(phraseParts[1].id,'newpart1');
assert.equal(phraseParts[0].end,2.3);assert.equal(phraseParts[0].words.length,2);
assert.equal(phraseParts[1].translations.en.status,'stale');assert.equal(originalCue.translations.en.status,'approved');
const mergedPhrase=require('../static/captions.js').mergeCaptions(...phraseParts);
assert.equal(mergedPhrase.words.length,3);assert.equal(mergedPhrase.translations.en.status,'stale');

// Step 5: Futuristic style, visualizer, bounce curve, and viral caption helper checks.
assert.equal(visualizerBars([0.2,0.8,0.5],10,5,640,360,{visualizer_style:'mirror',visualizer_position:'center'}).length,80);
assert.equal(visualizerBars([0.2,0.8,0.5],10,5,640,360,{visualizer_style:'pulse',visualizer_position:'bottom'}).length,32);
assert.ok(Math.abs(entranceScale('bounce',0)-0.65)<1e-6);
assert.ok(Math.abs(entranceScale('bounce',0.28*0.6)-1.12)<1e-6);
assert.ok(Math.abs(entranceScale('bounce',0.28)-1.0)<1e-6);

const longCue={id:'chunk_src_1',start:0,end:5,text:'One, two three four five.',words:[{text:'One,',start:0,end:0.8},{text:'two',start:0.9,end:1.8},{text:'three',start:1.9,end:2.8},{text:'four',start:2.9,end:3.8},{text:'five.',start:3.9,end:4.9}],translations:{en:{text:'One',source:'x',status:'approved',locked:false}}};
const chunked=chunkCues([longCue],3,(c,idx)=>`${c.id}_part_${idx}`);
assert.equal(chunked.length,2);
assert.equal(chunked[0].text,'One, two three');
assert.equal(chunked[1].text,'four five.');
assert.equal(chunked[0].id,'chunk_src_1');
assert.equal(chunked[1].id,'chunk_src_1_part_1');
assert.equal(chunked[0].words.length,3);
assert.equal(chunked[1].translations.en.status,'stale');
assert.doesNotThrow(()=>validate(chunked,10));

const stripped=transformCuesText([longCue],'strip_punct');
assert.equal(stripped[0].text,'One two three four five');
assert.equal(stripped[0].words[0].text,'One');
assert.equal(stripped[0].words[4].text,'five');
assert.equal(transformCuesText([{start:0,end:1,text:'hello world',words:[]} ],'upper')[0].text,'HELLO WORLD');
assert.equal(transformCuesText([{start:0,end:1,text:'HELLO WORLD',words:[]} ],'title')[0].text,'Hello World');
assert.equal(transformCuesText([{start:0,end:1,text:'HELLO',words:[]} ],'lower')[0].text,'hello');

const smoothed=closeGapsAndFixOverlaps([{id:'c1',start:0,end:1.0,text:'A',words:[]},{id:'c2',start:1.2,end:2.5,text:'B',words:[]},{id:'c3',start:2.3,end:3.6,text:'C',words:[]}],5,0.35);
assert.equal(smoothed[0].end,1.2,'Micro-gap <= 0.35s is closed');
assert.ok(smoothed[1].end<=smoothed[2].start,'Overlap between cues is resolved');
assert.doesNotThrow(()=>validate(smoothed,5));
console.log('Viral caption helpers and visualizer regression checks passed.');

const {balanced}=require('../static/captions.js');
for(const {text,widest,lines} of require('./fixtures/line_breaks.json')) assert.deepEqual(balanced(text,widest,end=>end,()=>[.1,.1]).split('\n'),lines,text);
assert.equal(balanced('',10,end=>end,()=>[0,0]),'');

// Lines stand apart as in the export: each reaches as far as the highest font in it, and the last one ends where the caption stands.
const {lineReach,fontsOf}=require('../static/captions.js'),drawn={letters:{a:'Own',ä:'Tall'},heights:{Own:[.9,.2],Tall:[1.2,.3]},middle:-.35};
assert.deepEqual(fontsOf('a ä a','Own',drawn.letters,false),['Own','Own','Tall','Tall','Own']);
assert.deepEqual(fontsOf('ä a','Own',drawn.letters,true),['Tall','Own','Own'],'Words that are written one by one have their spaces in the own font');
const near=(found,wanted)=>found.forEach((line,at)=>['above','below'].forEach((side,number)=>assert.ok(Math.abs(line[side]-wanted[at][number])<1e-9,`${at} ${side} ${line[side]}`)));
near(lineReach('a\na','Own',drawn,false),[[.9,.2],[.9,.225]]);
near(lineReach('aä\nä\na','Own',drawn,false),[[1.2,.3],[1.2,.3],[.9,.125]]);

const {computeLiveMusicState}=require('../static/captions.js');
const musicCfg={mainVol:1.0,musicVol:0.8,start:1.0,offset:2.0,duration:10.0,fadeIn:2.0,fadeOut:2.0,loop:true,ducking:true};
const beforeOffset=computeLiveMusicState(1.2,12,musicCfg,[]);
assert.equal(beforeOffset.active,false);
assert.equal(beforeOffset.musicVolume,0);
assert.equal(beforeOffset.videoVolume,1);

const midFadeIn=computeLiveMusicState(3.0,12,musicCfg,[]);
assert.equal(midFadeIn.active,true);
assert.equal(midFadeIn.targetTime,2.0);
assert.ok(Math.abs(midFadeIn.musicVolume-0.4)<1e-6,'Fade-in envelope scales musicVolume at rel=1s');

const loopWrap=computeLiveMusicState(16.0,5,{mainVol:1,musicVol:0.5,start:1,offset:0,loop:true},[]);
assert.equal(loopWrap.active,true);
assert.equal(loopWrap.targetTime,1.0,'Loop wraps cleanly inside avail segment [start..mp3Dur]');

const duckedState=computeLiveMusicState(6.0,20,musicCfg,[{start:5.5,end:6.5,text:'Speak'}]);
assert.equal(duckedState.ducked,true);
assert.ok(Math.abs(duckedState.musicVolume-0.8*0.35)<1e-6,'Cue-based ducking drops musicVolume to 35%');

const normState=computeLiveMusicState(5.0,20,{mainVol:2.0,musicVol:0.8,start:0,offset:0},[]);
assert.equal(normState.videoVolume,1.0);
assert.ok(Math.abs(normState.musicVolume-0.4)<1e-6,'Norm divisor keeps boosted mix bounded in [0,1]');

console.log('Live MP3 preview checks passed.');

globalThis.CaptionFraming??=require('../static/captions_framing.js');
// Cutting on the beat.
{
    const {beatCuts}=require('../static/captions.js'), steady=Array.from({length:59},(_,i)=>.2+i*.5);  // 120 beats a minute, 30 seconds
    const ends=cuts=>{let at=0;return cuts.map(([,duration])=>Number((at+=duration).toFixed(2)));};
    assert.deepEqual(ends(beatCuts({beats:steady,total:30,count:3})),[10.2,20.2,30],'the beat nearest to equal lengths');
    assert.deepEqual(ends(beatCuts({beats:steady,total:30,count:3,every:4})),[2.2,4.2,6.2],'the app stretches the last clip or leaves the rest open, as chosen');
    assert.deepEqual(ends(beatCuts({beats:steady.map(beat=>beat+5),total:30,count:3,every:4})),[5.2,7.2,9.2],'a long beginning without a beat is a clip of its own');
    assert.equal(beatCuts({beats:steady,total:30,count:9,every:8}),null,'the clips do not fit');
    const again=beatCuts({beats:steady,total:30,count:3,every:4,loop:true});
    assert.deepEqual(again.map(([index])=>index),[0,1,2,0,1,2,0,1,2,0,1,2,0,1,2],'clips that repeat are written out');
    assert.deepEqual([ends(again)[13],ends(again)[14]],[28.2,30]);
    // More changes than a video may have clips: the next round starts so that its changes are on the beat again.
    const most=beatCuts({beats:steady,total:30,count:2,every:1,loop:true,most:10}),round=ends(most)[9];
    assert.equal(most.length,10);
    for(const end of ends(most).slice(0,9)) assert.ok(Math.abs((round+end-.2)%.5)<.011||Math.abs((round+end-.2)%.5-.5)<.011,`${round+end}`);
    for(const [total,count] of [[8,12],[8,20],[30,60],[3,12]]) {
        const lengths=beatCuts({beats:steady.filter(beat=>beat<total),total,count}).map(([,duration])=>duration);
        assert.ok(lengths.every(duration=>duration>=.1)&&Math.abs(lengths.reduce((sum,one)=>sum+one,0)-total)<.02,`${count} clips in ${total} seconds: ${lengths}`);
    }

    // One choice after another: clips that were written out do not count as clips of their own.
    const {onTheBeat}=require('../static/captions.js'),three=['a','b','c'].map(asset=>({asset,duration:0})),order=clips=>clips.map(clip=>clip.asset).join(''),pace=(clips,every,more={})=>onTheBeat(clips,{beats:steady,total:30,every,loop:true,...more});
    const every1=pace(three,1);
    assert.equal(every1.length,60-1);
    for(const every of [2,4,8]) assert.deepEqual(pace(every1,every),pace(three,every),`every beat, then every ${every}`);
    assert.deepEqual(pace(pace(every1,8),1),every1,'and back again, in the same order');
    assert.deepEqual(pace(every1,0,{from:3}),pace(three,0),'equal lengths again for the three clips');
    assert.equal(pace(every1,0).length,every1.length,'clips that somebody put there are kept');
    const same=[{asset:'a',duration:0},{asset:'a',duration:0}];
    assert.deepEqual(pace(pace(same,1),4),pace(same,4),'two copies of one clip');
    // One copy was changed: it stays, and only copies at the end go. When it would go itself, nothing is done.
    const changed=at=>every1.map((clip,i)=>i===at?{...clip,frame:{size:2,x:50,y:50}}:clip);
    assert.deepEqual([pace(changed(4),4).length,pace(changed(4),4)[4].frame.size,order(pace(changed(4),4))],[15,2,'abcabcabcabcabc']);
    assert.equal(pace(changed(40),4),null);
    assert.equal(onTheBeat(every1,{beats:steady,total:30,every:4}),null,'clips that do not repeat are all kept, so they do not fit');

    assert.ok(beatCuts({beats:steady,total:30,count:60,every:0}).every(([,duration])=>duration>=.1));
}
console.log('Beat cut checks passed.');

// Freeze: the clip, its picture that stands still, and the rest of the clip.
{
    const {freezeSequence}=require('../static/captions.js'),held={name:'still',duration:2,make:{kind:'freeze'}},glide={size:1,x:50,y:50,to:{size:2,x:0,y:100},ease:'even'};
    const plain=[{asset:'x',duration:3},{asset:'a',duration:4,speed:2,source_start:1},{asset:'y',duration:3}],made=freezeSequence(plain,1,1,4,held);
    assert.equal(made.at,2);
    assert.deepEqual(made.clips,[plain[0],{...plain[1],duration:1},held,{...plain[1],duration:3,source_start:3},plain[2]]);
    const framed=freezeSequence([{asset:'a',duration:4,frame:glide}],0,1,4,held);
    assert.deepEqual(framed.clips.map(clip=>clip.frame.span||clip.frame.size),[[0,.25],1.25,[.25,1]],'the clip stops in the middle of its glide and goes on from there');
    assert.deepEqual([freezeSequence(plain,1,.05,4,held).at,freezeSequence(plain,1,3.95,4,held).at,freezeSequence(plain,1,.05,4,held).clips.length],[1,2,4],'no sliver at an end');
}
console.log('Freeze checks passed.');
