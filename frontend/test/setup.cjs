// Jest setup — loads @testing-library/jest-dom matchers.
require("@testing-library/jest-dom");

// jsdom lacks Node's TextEncoder/TextDecoder globals (used by api.ts NDJSON client).
const { TextEncoder, TextDecoder } = require("util");
const { ReadableStream } = require("stream/web");
global.TextEncoder = TextEncoder;
global.TextDecoder = TextDecoder;
global.ReadableStream = ReadableStream;

// jsdom lacks ResizeObserver (MapCanvas uses it to re-fit the map on resize).
if (typeof global.ResizeObserver === "undefined") {
  global.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  };
}
