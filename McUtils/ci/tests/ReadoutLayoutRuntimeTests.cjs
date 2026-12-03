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
