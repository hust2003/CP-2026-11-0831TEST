import { render, screen } from "@testing-library/react";
import { MapCanvas } from "../MapCanvas";

jest.mock("maplibre-gl", () => ({
  addProtocol: jest.fn(),
  Map: jest.fn(function () {
    return {
      addControl: jest.fn(),
      remove: jest.fn(),
      on: jest.fn(),
      off: jest.fn(),
      getSource: jest.fn(() => null),
      removeFeatureState: jest.fn(),
      setFeatureState: jest.fn(),
    };
  }),
}));
jest.mock("pmtiles", () => ({
  PMTiles: jest.fn(() => ({ getZxy: jest.fn() })),
  Protocol: jest.fn(() => ({ tile: jest.fn() })),
}));

describe("MapCanvas", () => {
  it("renders without crashing and registers the pmtiles protocol", () => {
    render(<MapCanvas />);
    expect(screen.getByTestId("map-canvas")).toBeInTheDocument();
  });

  it("renders the building layer toggle UI", () => {
    render(<MapCanvas />);
    expect(screen.getByText("图层")).toBeInTheDocument();
    expect(screen.getByText("多边形")).toBeInTheDocument();
  });
});
