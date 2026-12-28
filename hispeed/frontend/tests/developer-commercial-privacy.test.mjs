import assert from "node:assert/strict";
import test from "node:test";
import { customerTask, customerModel } from "../src/pages/developers/customer-view.ts";

test('Seedance public identity covers old catalog, examples and historical tasks', () => {
  const input = {id: 'dreamkey-seedance-2-5', name: 'Seedance 2.5 · DreamKey',
    description: 'DreamKey 视频生成。', parameters: {}, defaults: {}, pricing_unit: 'points',
    protocols: {native: {model: 'dreamkey-seedance-2-5'}, wavespeed: {
      model: 'hispeed/dreamkey-seedance-2-5', submit_path: '/hispeed/dreamkey-seedance-2-5'}}};
  const result = customerModel(input);
  assert.equal(result.id, 'doubao-seedance-2-5-260628');
  assert.equal(result.name, 'Seedance 2.5');
  assert.doesNotMatch(JSON.stringify(result), /dreamkey/i);
  assert.equal(customerTask({model: input.id}).model, result.id);
  assert.equal(input.id, 'dreamkey-seedance-2-5');
});

test("old task responses cannot expose internal prices through customer JSON", () => {
  const input = {task_id:"same-task",model:"image",status:"succeeded",source:"api",prompt:"keep prompt",parameters:{mode:"image-edit"},input_files:[{file_id:1,role:"supplier_images"}],outputs:[{file_id:2,type:"image",url:"/private-output"}],quoted_points:152,charged_points:88,
    billing:{settled:true,capped_at_quote:false,supplier_cost:"0.58477",multiplier:"1.5",sale_amount:"0.877155",point_value:"0.01",charged_amount:"0.88"},
    provider_snapshot:{secret:"private-connection"}};
  const original=structuredClone(input);
  const result=customerTask(input);
  assert.deepEqual(result.billing,{settled:true,capped_at_quote:false});
  assert.equal(result.task_id,"same-task");
  assert.equal(result.charged_points,88);
  assert.deepEqual(result.outputs,input.outputs);
  assert.doesNotMatch(JSON.stringify(result),/supplier_cost|multiplier|sale_amount|point_value|charged_amount|provider_snapshot|private-connection|0\.58477/);
  assert.deepEqual(input,original);
});

test("old model responses retain audio routing without merchant identity or margins", () => {
  const input={id:"speech",modality:"text",task_type:"speech_to_text",parameters:{},defaults:{},pricing_unit:"points",
    supplier:{name:"private-name",model:"private-upstream",category:"audio",channels:[{cost:2}],price_note:"cost x 1.5"},pricing:{multiplier:"1.5"}};
  const result=customerModel(input);
  assert.deepEqual(result.supplier,{category:"audio"});
  assert.doesNotMatch(JSON.stringify(result),/private-name|private-upstream|price_note|channels|multiplier/);
});

test("customer descriptions omit internal annotations while schemas keep valid inputs",()=>{
  const input={id:"image",description:"支持图片编辑。响应快、成本低，支持多张参考图。",parameters:{mode:{type:"string",description:"首帧图生。按模式路由到上游 SKU。",enum:["first-frame"],default:"first-frame"}},defaults:{},pricing_unit:"points",
    input_schema:{type:"object",properties:{custom:{type:"object",description:"供应商内部说明",default:{description:"用户业务成本"},enum:[{description:"用户业务成本"}]}}}};
  const original=structuredClone(input);const result=customerModel(input);
  assert.doesNotMatch(result.description,/成本/);
  assert.doesNotMatch(result.parameters.mode.description,/上游/);
  assert.deepEqual(result.parameters.mode.enum,["first-frame"]);
  assert.deepEqual(result.input_schema.properties.custom.default,{description:"用户业务成本"});
  assert.deepEqual(result.input_schema.properties.custom.enum,[{description:"用户业务成本"}]);
  assert.deepEqual(input,original);
});


test("customer descriptions omit supplier ownership without changing parameter values",()=>{
  const result=customerModel({id:"doubao-seedream-5-5",name:"Seedream 5.5",description:"字节跳动 Seedream 5.5 图像生成模型。OpenAI 图像编辑能力。",parameters:{mode:{enum:["OpenAI-original"]}},defaults:{},pricing_unit:"points"});
  assert.doesNotMatch(result.description,/字节跳动|OpenAI/);
  assert.match(result.description,/Seedream 5.5/);
  assert.deepEqual(result.parameters.mode.enum,["OpenAI-original"]);
});


test("customer help omits adapter and channel notes but keeps useful capability instructions",()=>{
  const result=customerModel({id:"audio",description:"控制语速 (adapter 换算为厂商 speed)。按所选渠道生成。支持 MP3 输出。",parameters:{voice:{description:"选择音色。adapter 映射到厂商 voice_id。",enum:["supplier-original"]}},defaults:{},pricing_unit:"points"});
  assert.doesNotMatch(JSON.stringify(result),/adapter|厂商|渠道/);assert.match(result.description,/控制语速/);assert.match(result.description,/支持 MP3/);assert.deepEqual(result.parameters.voice.enum,["supplier-original"]);
});
