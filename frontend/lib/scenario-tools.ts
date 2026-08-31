/** Tool definitions for LLM co-pilot — Tier 1: 12 write tools. */

export interface ToolDefinition {
  name: string;
  description: string;
  parameters: Record<string, unknown>;
}

export const WRITE_TOOLS: ToolDefinition[] = [
  { name: "addSource", description: "添加热源到场景", parameters: { type: "object", properties: { sourceType: { type: "string" }, capacityMw: { type: "number" }, zoneId: { type: "string" } }, required: ["sourceType", "capacityMw", "zoneId"] } },
  { name: "removeSource", description: "从场景移除热源", parameters: { type: "object", properties: { sourceType: { type: "string" }, zoneId: { type: "string" } }, required: ["sourceType", "zoneId"] } },
  { name: "modifyCapacity", description: "修改热源容量", parameters: { type: "object", properties: { sourceType: { type: "string" }, zoneId: { type: "string" }, capacityMw: { type: "number" } }, required: ["sourceType", "zoneId", "capacityMw"] } },
  { name: "modifyStorage", description: "修改储热参数", parameters: { type: "object", properties: { storageType: { type: "string" }, zoneId: { type: "string" }, capacityMwh: { type: "number" } }, required: ["storageType", "zoneId", "capacityMwh"] } },
  { name: "modifyPipe", description: "修改管段参数", parameters: { type: "object", properties: { fromZone: { type: "string" }, toZone: { type: "string" }, diameterMm: { type: "number" } }, required: ["fromZone", "toZone", "diameterMm"] } },
  { name: "modifyEconomicParam", description: "修改经济参数", parameters: { type: "object", properties: { paramName: { type: "string" }, value: { type: "number" } }, required: ["paramName", "value"] } },
  { name: "modifyComfort", description: "修改舒适度设定", parameters: { type: "object", properties: { tMin: { type: "number" }, tMax: { type: "number" } }, required: ["tMin", "tMax"] } },
  { name: "runOptimize", description: "触发优化计算", parameters: { type: "object", properties: { scenarioId: { type: "string" } }, required: ["scenarioId"] } },
  { name: "compareResults", description: "对比两次优化结果", parameters: { type: "object", properties: { scenarioId1: { type: "string" }, scenarioId2: { type: "string" } }, required: ["scenarioId1", "scenarioId2"] } },
  { name: "explainResult", description: "解释优化结果", parameters: { type: "object", properties: { scenarioId: { type: "string" } }, required: ["scenarioId"] } },
  { name: "diagnoseInfeasibility", description: "诊断不可行性", parameters: { type: "object", properties: { scenarioId: { type: "string" } }, required: ["scenarioId"] } },
  { name: "suggestImprovement", description: "建议改进方案", parameters: { type: "object", properties: { scenarioId: { type: "string" } }, required: ["scenarioId"] } },
];
