/**
 * 品牌图标生成：由 public/ 下的 SVG 源文件渲染 PWA / 移动端 PNG 与 favicon.ico。
 * 用法：npm i --no-save sharp && node tools/generate-icons.mjs
 * 源文件：public/favicon.svg（浅色圆角底板）、public/brand-mark.svg（透明底标记）
 */
import { readFileSync, writeFileSync, mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import sharp from "sharp";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const pub = join(root, "public");
const icons = join(pub, "icons");
mkdirSync(icons, { recursive: true });

const tile = readFileSync(join(pub, "favicon.svg"));
const mark = readFileSync(join(pub, "brand-mark.svg"));

async function render(svg, size, out) {
  await sharp(svg, { density: Math.max(96, Math.ceil((size / 64) * 96 * 2)) })
    .resize(size, size, { fit: "contain", background: { r: 0, g: 0, b: 0, alpha: 0 } })
    .png({ compressionLevel: 9 })
    .toFile(out);
}

// PWA / 浏览器图标（浅色圆角底板）
await render(tile, 192, join(icons, "icon-192.png"));
await render(tile, 512, join(icons, "icon-512.png"));
// maskable：全幅底板 + 安全区内标记（Android 会裁切四周）
await sharp({
  create: { width: 512, height: 512, channels: 4, background: "#eef9f3" },
})
  .composite([
    {
      input: await sharp(mark, { density: 384 }).resize(310, 310).png().toBuffer(),
      top: 101,
      left: 101,
    },
  ])
  .png({ compressionLevel: 9 })
  .toFile(join(icons, "maskable-512.png"));
// iOS 主屏图标（不透明）
await render(tile, 180, join(pub, "apple-touch-icon.png"));
// 传统 favicon 尺寸
await render(tile, 32, join(pub, "favicon-32.png"));
await render(tile, 16, join(pub, "favicon-16.png"));

// favicon.ico：PNG 编码的多尺寸 ICO 容器（Vista+ 浏览器均支持）
const icoSizes = [16, 32, 48];
const pngs = await Promise.all(
  icoSizes.map((s) => sharp(tile, { density: 384 }).resize(s, s).png().toBuffer()),
);
const header = Buffer.alloc(6);
header.writeUInt16LE(0, 0);
header.writeUInt16LE(1, 2);
header.writeUInt16LE(icoSizes.length, 4);
const entries = [];
let offset = 6 + 16 * icoSizes.length;
icoSizes.forEach((s, i) => {
  const e = Buffer.alloc(16);
  e.writeUInt8(s >= 256 ? 0 : s, 0);
  e.writeUInt8(s >= 256 ? 0 : s, 1);
  e.writeUInt8(0, 2);
  e.writeUInt8(0, 3);
  e.writeUInt16LE(1, 4);
  e.writeUInt16LE(32, 6);
  e.writeUInt32LE(pngs[i].length, 8);
  e.writeUInt32LE(offset, 12);
  offset += pngs[i].length;
  entries.push(e);
});
writeFileSync(join(pub, "favicon.ico"), Buffer.concat([header, ...entries, ...pngs]));

console.log("icons generated →", icons);
