import { describe, expect, it } from "vitest";
import { splitParts } from "@/api/files";

describe("splitParts", () => {
  it("空文件返回单个空区间", () => {
    expect(splitParts(0, 100)).toEqual([[0, 0]]);
  });

  it("小于一块的文件", () => {
    expect(splitParts(10, 100)).toEqual([[0, 10]]);
  });

  it("整除边界", () => {
    expect(splitParts(200, 100)).toEqual([
      [0, 100],
      [100, 200],
    ]);
  });

  it("非整除尾部", () => {
    expect(splitParts(250, 100)).toEqual([
      [0, 100],
      [100, 200],
      [200, 250],
    ]);
  });
});
