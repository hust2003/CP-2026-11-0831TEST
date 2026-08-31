import { render, screen } from "@testing-library/react";
import {
  BenchmarkRadarChart,
  type BenchmarkDim,
  type BenchmarkSeries,
} from "../BenchmarkRadarChart";

const DIMS: BenchmarkDim[] = [
  { key: "invest", label: "投资", unit: "亿元/年", higherIsBetter: false },
  { key: "renewable", label: "新能源消纳", unit: "%", higherIsBetter: true },
];

const SERIES: BenchmarkSeries[] = [
  { name: "单区", values: { invest: 100, renewable: 20 } },
  { name: "多区", values: { invest: 80, renewable: 30 } },
];

describe("BenchmarkRadarChart", () => {
  it("renders empty state when no series", () => {
    render(<BenchmarkRadarChart dims={DIMS} series={[]} />);
    expect(screen.getByText("无对比数据")).toBeInTheDocument();
  });

  it("renders chart with both series", () => {
    render(<BenchmarkRadarChart dims={DIMS} series={SERIES} />);
    // jsdom 无布局尺寸——ResponsiveContainer 渲染空；验证容器存在
    expect(screen.getByTestId("benchmark-radar")).toBeInTheDocument();
  });

  it("renders empty state when no dims", () => {
    render(<BenchmarkRadarChart dims={[]} series={SERIES} />);
    expect(screen.getByText("无对比数据")).toBeInTheDocument();
  });
});
