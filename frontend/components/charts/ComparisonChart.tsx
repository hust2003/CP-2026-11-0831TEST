"use client";

import {
  LineChart,
  Line,
  XAxis,
  YAxis,
  Tooltip,
  ResponsiveContainer,
  Legend,
} from "recharts";

interface Props {
  hourly: Array<{ time: number; lpDispatch: number; simDispatch: number }>;
  sourceId: string;
}

export function ComparisonChart({ hourly, sourceId }: Props) {
  const data = hourly.map((h) => ({ time: h.time, LP: h.lpDispatch, 仿真: h.simDispatch }));
  return (
    <div className="h-40">
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={data} margin={{ top: 8, right: 16, bottom: 8, left: 8 }}>
          <XAxis dataKey="time" tick={false} />
          <YAxis width={40} unit=" MW" />
          <Tooltip />
          <Legend wrapperStyle={{ fontSize: 11 }} />
          <Line dataKey="LP" stroke="#21918c" strokeWidth={2} dot={false} name={`LP · ${sourceId}`} />
          <Line
            dataKey="仿真"
            stroke="#fc8d59"
            strokeWidth={2}
            dot={false}
            strokeDasharray="4 2"
            name={`仿真 · ${sourceId}`}
          />
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}
