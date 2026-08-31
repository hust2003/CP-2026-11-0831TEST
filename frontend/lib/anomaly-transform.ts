import type {
  Anomaly,
  DiagnosticsAnomaly,
  DiagnosticsResponse,
  NetworkResult,
} from "@/types/scenario";

/** Map a diagnostics anomalyType to the store's Anomaly.type union. */
function mapType(anomalyType: string): Anomaly["type"] {
  if (anomalyType === "under_utilized" || anomalyType === "over_utilized") {
    return "utilization";
  }
  if (anomalyType.includes("efficien")) return "efficiency";
  if (anomalyType.includes("veloc")) return "velocity";
  if (anomalyType.includes("temp")) return "temperature";
  if (anomalyType.includes("press")) return "pressure";
  return "other";
}

/**
 * Convert diagnostics anomalies into map-renderable store anomalies.
 *
 * Diagnostics carry no coordinates; lon/lat are resolved by matching
 * ``deviceId`` against the network's heat sources.  Unmatched anomalies
 * (e.g. Tier-C scenarios with null coordinates) are omitted from the map
 * layer — the ValidatePanel still lists them from the raw diagnostics
 * result.
 */
export function diagnosticsToMapAnomalies(
  diag: DiagnosticsResponse,
  network: NetworkResult | null,
): Anomaly[] {
  const sourceById = new Map(
    (network?.heatSources ?? []).map((s) => [s.id, s]),
  );
  const out: Anomaly[] = [];
  for (const a of diag.anomalies) {
    const src = sourceById.get(a.deviceId);
    if (src && src.lon != null && src.lat != null) {
      out.push({
        id: a.deviceId,
        type: mapType(a.anomalyType),
        message: a.description,
        lon: src.lon,
        lat: src.lat,
      });
    }
  }
  return out;
}

/** Human-readable label for the panel list (no coordinates needed). */
export function anomalyLabel(a: DiagnosticsAnomaly): string {
  const dev = a.deviceId || a.deviceType;
  const sev = a.severity >= 0.6 ? "严重" : a.severity >= 0.3 ? "警告" : "提示";
  return `[${sev}] ${dev} — ${a.description}`;
}
