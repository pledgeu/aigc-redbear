import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";
import * as vue from "vue";

const source = readFileSync(new URL("../src/pages/open-platform/publication-form.ts", import.meta.url), "utf8");
const code = ts.transpileModule(source, {
  compilerOptions: {module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022},
}).outputText;

function form(t, call = () => assert.fail("unexpected API request")) {
  const scope = vue.effectScope();
  t.after(() => scope.stop());
  const exports = {};
  new Function("require", "exports", code)((name) => {
    if (name === "vue") return vue;
    if (name === "./api") return { call };
    assert.fail(name);
  }, exports);
  return scope.run(() => exports.usePublicationForm());
}

test("only the selected secret crosses the connection boundary and neither appears in publication", (t) => {
  const f = form(t);
  const common = {label:"test",base_url:"https://example.invalid",upstream_model:"fixture"};
  Object.assign(f.form, common, {api_key:"never-public",secret_ref:"TEST_KEY"});
  assert.deepEqual(f.connectionPayload(), {...common, api_key:"never-public"});
  f.credentialMode.value = "reference";
  assert.deepEqual(f.connectionPayload(), {...common, secret_ref:"TEST_KEY"});
  Object.assign(f.release,{connection_id:"fixture",provider_cost_cny:"0.15",public_id:"p",display_name:"Public"});
  assert.deepEqual(f.publicationPayload(), {
    public_id:"p",display_name:"Public",description:"",connection_id:"fixture",provider_cost_cny:"0.15",
    defaults:{size:"1024x1024"},parameters:{size:{type:"string",enum:["1024x1024"]}},
  });
});

test("registered speech payloads retain voice settings without leaking previous model defaults", async (t) => {
  const speech = {model_code:"speech",task_type:"text_to_audio",parameters:{speaker:{type:"string",enum:["a","b",1]}},defaults:{speaker:"a",duration:4}};
  const image = {model_code:"image",task_type:"text_to_image",parameters:{},defaults:{size:"fixed"}};
  const f=form(t, async path => {
    assert.equal(path, "/eligible-models");
    return {items:[speech,image]};
  });
  f.source.value = "registered";
  assert.throws(() => f.publicationPayload(), /请选择/);
  await f.loadEligible();
  f.selection.value=f.identity(speech);
  await vue.nextTick();
  assert.deepEqual(f.voices.value,["a","b"]);
  assert.deepEqual(JSON.parse(f.defaultsText.value), {duration:4});
  f.speaker.value=" b ";
  assert.deepEqual(f.publicationPayload().defaults,{duration:4,speaker:"b"});
  assert.equal(speech.defaults.speaker,"a");
  f.speaker.value="";
  assert.throws(()=>f.publicationPayload(),/speaker/);
  f.selection.value=f.identity(image);
  await vue.nextTick();
  assert.deepEqual(f.publicationPayload().defaults,{size:"fixed"});
  assert.equal(f.speaker.value,"");
  assert.ok(!("connection_id" in f.publicationPayload()));
  for(const value of ["null","[]","x","0"]){
    f.schemaText.value=value;
    assert.throws(()=>f.publicationPayload(),/JSON/);
  }
});

test("model list loads are single-flight and a failed read can be retried", async (t) => {
  let calls = 0;
  const f=form(t, async ()=> {
    if (++calls===1) throw new Error("offline");
    return {items:[]};
  });
  await Promise.all([f.loadEligible(),f.loadEligible()]);
  assert.equal(calls,1);
  assert.equal(f.eligibleError.value,"offline");
  assert.equal(f.eligibleLoading.value,false);
  await f.loadEligible();
  assert.equal(calls,2);
  assert.equal(f.eligibleError.value,"");
});
