/** ONNX Runtime Web + WebGPU 推理封装。

加载两个预训练模型:
    load_forecast.onnx  — LSTM 负荷预测 (过去 72h → 未来 48h 热需求)
    mpc_policy.onnx     — MPC 策略网络 (state [~80] → dispatch action [~30])

每 6h 控制周期: 两步推理串联，<1ms + <1ms = 实时。

使用:
    const forecast = await loadForecastModel("/models/load_forecast.onnx");
    const policy = await loadPolicyModel("/models/mpc_policy.onnx");
    const demand = await inferForecast(forecast, past72hFeatures); // Float32Array [48]
    const action = await inferPolicy(policy, stateVector);          // Float32Array [30]
*/

import * as ort from "onnxruntime-web";

// ---- Load forecast model ----

export async function loadForecastModel(
  modelPath: string
): Promise<ort.InferenceSession> {
  return await ort.InferenceSession.create(modelPath, {
    executionProviders: ["webgpu", "wasm"],
  });
}

/** 输入: [1, 72, 8] tensor (72h 窗口 × 8 特征) */
export async function inferForecast(
  session: ort.InferenceSession,
  encoderInput: Float32Array,  // [72 * 8]
  decoderInput: Float32Array,  // [48 * 8] — weather forecast + time features
): Promise<Float32Array> {
  const enc = new ort.Tensor("float32", encoderInput, [1, 72, 8]);
  const dec = new ort.Tensor("float32", decoderInput, [1, 48, 8]);
  const outputs = await session.run({ x_enc: enc, x_dec: dec });
  const heatDemand = outputs.heat_demand;
  if (!heatDemand) throw new Error("ONNX forecast model missing heat_demand output");
  return heatDemand.data as Float32Array;  // [48]
}

// ---- Load policy model ----

export async function loadPolicyModel(
  modelPath: string
): Promise<ort.InferenceSession> {
  return await ort.InferenceSession.create(modelPath, {
    executionProviders: ["webgpu", "wasm"],
  });
}

/** 输入: [1, state_dim] tensor */
export async function inferPolicy(
  session: ort.InferenceSession,
  state: Float32Array
): Promise<Float32Array> {
  const input = new ort.Tensor("float32", state, [1, state.length]);
  const outputs = await session.run({ input });
  const action = outputs.action;
  if (!action) throw new Error("ONNX policy model missing action output");
  return action.data as Float32Array;
}
