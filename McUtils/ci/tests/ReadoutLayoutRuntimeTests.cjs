/* Resize lifecycle contracts against the shipped runtime; geometry needs browser QA. */
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs'), path = require('node:path'), vm = require('node:vm');
const root = path.resolve(__dirname,'../..');
function environment() {
  const elements = new Map(), observers = [], frames = new Map(); let counter=0;
  class Observer {
    constructor(callback) { this.callback=callback; observers.push(this); }
    observe(element) { this.element=element; }
    disconnect() { this.disconnected=true; }
  }
  const context = vm.createContext({console,Promise,Map,Set,WeakMap,URL,JSON,Math,Number,Object,Array,
    setTimeout,clearTimeout,queueMicrotask,AbortController,performance,
    HTMLElement:class {},CustomEvent:class {},MutationObserver:class {observe(){} disconnect(){}},
    document:{readyState:'complete',currentScript:null},ResizeObserver:Observer,
    customElements:{get:key=>elements.get(key),define:(key,value)=>elements.set(key,value)},
    requestAnimationFrame:callback=>{const id=++counter;frames.set(id,callback);return id},
    cancelAnimationFrame:id=>frames.delete(id)});
  context.window=context;
  const flush=()=>{const tasks=[...frames.values()];frames.clear();tasks.forEach(callback=>callback())};
  return {context,elements,observers,frames,flush};
}

test('native scenes preserve aspect and controller identity, coalesce resize and dispose',()=>{
  const env=environment();
  vm.runInContext(fs.readFileSync(path.join(root,'Jupyter/Apps/resources/native.js'),'utf8'),env.context);
  const Root=env.elements.get('mcui-root'),scope=new Root();scope.connect();
  let redraws=0;const attributes=new Map();const controller={identity:'native'};
  const scene={controller,runtime:{triggerRedraw(){redraws++}},parentElement:{style:{}},
    getAttribute:key=>attributes.get(key),setAttribute:(key,value)=>attributes.set(key,value)};
  const figure={isConnected:true,closest:()=>scope,getAttribute:()=>'[460,340]',querySelectorAll:()=>[scene]};
  scope.querySelectorAll=()=>[figure];scope.update();
  assert.equal(env.observers.length,1);
  const observer=env.observers[0];
  observer.callback([{contentRect:{width:300}}]);observer.callback([{contentRect:{width:200}}]);
  assert.equal(env.frames.size,1);env.flush();
  assert.equal(attributes.get('width'),'200px');
  assert.equal(parseFloat(attributes.get('height')),200*340/460);
  assert.equal(scene.controller,controller);assert.equal(redraws,1);
  observer.callback([{contentRect:{width:150}}]);scope.disconnect();
  assert.ok(observer.disconnected);assert.equal(env.frames.size,0);
});

test('Plotly resize uses its native API and cleans up observer and queued frame',async()=>{
  const env=environment();let resized=0,purged=0;
  env.context.Plotly={newPlot:async()=>{},react:async()=>{},purge(){purged++},Plots:{resize:async()=>{resized++}}};
  const source=fs.readFileSync(path.join(root,'Jupyter/JHTML/resources/javascript.js'),'utf8')
    .replace('const adapters = new Map();','const adapters = new Map(); globalThis.testAdapters=adapters;');
  vm.runInContext(source,env.context);
  const cleanup=[];const element={isConnected:true,on(){},removeListener(){}};
  env.context.testAdapters.get('plotly')({element,options:{figure:{data:[],layout:{}}},
    input(){},publish(){},cleanup:callback=>cleanup.push(callback),fail:error=>{throw error}});
  for(let i=0;i<20&&!env.observers.length;i++)await new Promise(resolve=>setTimeout(resolve,0));
  assert.equal(env.observers.length,1);
  const observer=env.observers[0];
  observer.callback([{contentRect:{width:100,height:100}}]);observer.callback([{contentRect:{width:200,height:100}}]);
  assert.equal(env.frames.size,1);env.flush();assert.equal(resized,1);
  observer.callback([{contentRect:{width:100,height:100}}]);cleanup.forEach(callback=>callback());
  assert.ok(observer.disconnected);assert.equal(env.frames.size,0);assert.equal(purged,1);
});

test('Plotly Readout registers native animation frames after its base traces',async()=>{
  const env=environment(),calls=[];
  env.context.Plotly={
    async newPlot(){calls.push('plot');},
    async addFrames(element,frames){calls.push(['frames',JSON.parse(JSON.stringify(frames))]);},
    async react(){},purge(){},Plots:{resize:async()=>{}}
  };
  const source=fs.readFileSync(path.join(root,'Jupyter/JHTML/resources/javascript.js'),'utf8')
    .replace('const adapters = new Map();','const adapters = new Map(); globalThis.testAdapters=adapters;');
  vm.runInContext(source,env.context);
  const frames=[{name:'0',data:[{x:[0],y:[1]}],traces:[1]}];
  env.context.testAdapters.get('plotly')({element:{isConnected:true,on(){},removeListener(){}},
    options:{figure:{data:[{x:[0],y:[0]}],layout:{},frames}},input(){},publish(){},cleanup(){},fail:error=>{throw error}});
  for(let i=0;i<20&&calls.length<2;i++)await new Promise(resolve=>setTimeout(resolve,0));
  assert.equal(calls[0],'plot');assert.deepEqual(calls[1],['frames',frames]);
  assert.equal(env.observers.length,1);
});

test('Plotly animation loading respects disposal during asynchronous initialization',async()=>{
  const env=environment(),cleanup=[];let complete,registered=0,purged=0;
  env.context.Plotly={newPlot:()=>new Promise(resolve=>{complete=resolve;}),
    async addFrames(){registered++;},async react(){},purge(){purged++;}};
  const source=fs.readFileSync(path.join(root,'Jupyter/JHTML/resources/javascript.js'),'utf8')
    .replace('const adapters = new Map();','const adapters = new Map(); globalThis.testAdapters=adapters;');
  vm.runInContext(source,env.context);
  env.context.testAdapters.get('plotly')({element:{isConnected:true,on(){},removeListener(){}},
    options:{figure:{data:[],layout:{},frames:[{name:'0',data:[]}]}},input(){},publish(){},
    cleanup:callback=>cleanup.push(callback),fail:error=>{throw error}});
  for(let i=0;i<20&&!complete;i++)await new Promise(resolve=>setTimeout(resolve,0));
  cleanup.forEach(callback=>callback());complete();
  for(let i=0;i<20&&!purged;i++)await new Promise(resolve=>setTimeout(resolve,0));
  assert.equal(registered,0);assert.equal(purged,1);assert.equal(env.observers.length,0);
});


test('native animation controls consume interruption but report actual failures',async()=>{
  const env=environment(),handlers=new Map(),cleanup=[],failures=[],calls=[];
  env.context.Plotly={newPlot:async()=>{},addFrames:async()=>{},purge(){},Plots:{resize:async()=>{}},
    animate:async(element,...args)=>{calls.push(args);if(args[0]==='broken')throw new Error('broken frame');throw undefined;}};
  const source=fs.readFileSync(path.join(root,'Jupyter/JHTML/resources/javascript.js'),'utf8')
    .replace('const adapters = new Map();','const adapters = new Map(); globalThis.testAdapters=adapters;');
  vm.runInContext(source,env.context);
  const element={isConnected:true,on:(name,fn)=>handlers.set(name,fn),removeListener:name=>handlers.delete(name)};
  env.context.testAdapters.get('plotly')({element,options:{figure:{data:[],layout:{}}},input(){},publish(){},
    cleanup:callback=>cleanup.push(callback),fail:error=>failures.push(error)});
  for(let i=0;i<20&&!handlers.has('plotly_buttonclicked');i++)await new Promise(resolve=>setTimeout(resolve,0));
  const button=handlers.get('plotly_buttonclicked'),slider=handlers.get('plotly_sliderchange');
  button({menu:{name:'caller-menu'},button:{execute:false,args:['untouched']}});
  button({menu:{name:'mcutils-animation'},button:{execute:false,args:['play']}});
  slider({interaction:false,slider:{name:'mcutils-animation'},step:{execute:false,args:['programmatic']}});
  slider({interaction:true,slider:{name:'mcutils-animation'},step:{execute:false,args:['seek']}});
  button({menu:{name:'mcutils-animation'},button:{execute:false,args:['broken']}});
  await new Promise(resolve=>setTimeout(resolve,0));
  assert.equal(calls.length,3);assert.equal(failures.length,1);assert.equal(failures[0].message,'broken frame');
  cleanup.forEach(callback=>callback());assert.equal(handlers.size,0);
});
