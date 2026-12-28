// ZIP32, method STORE. Media is already compressed. Keep the original Blob
// parts and checksum one chunk at a time instead of copying every file into JS.
export const maxArchiveBytes = 256 * 1024 * 1024;
const crcTable = Uint32Array.from({ length: 256 }, (_, index) => {
  let value = index;
  for (let bit = 0; bit < 8; bit++)
    value = (value >>> 1) ^ (value & 1 ? 0xedb88320 : 0);
  return value;
});

async function crc32(file: File, signal: AbortSignal) {
  let crc = -1;
  const chunk = 512 * 1024;
  for (let i = 0; i < file.size; i += chunk) {
    signal.throwIfAborted();
    const bytes = new Uint8Array(await file.slice(i, i + chunk).arrayBuffer());
    for (let offset = 0; offset < bytes.length; offset++)
      crc = (crc >>> 8) ^ crcTable[(crc ^ bytes[offset]!) & 255]!;
  }
  return ~crc;
}

export async function resultZip(files: File[], signal: AbortSignal) {
  if (
    files.length > 65534 ||
    files.reduce((n, f) => n + f.size, 0) > maxArchiveBytes
  )
    throw new Error("请分批下载，每批最多 256 MiB。");
  const bodies: BlobPart[] = [],
    directory: BlobPart[] = [];
  let offset = 0,
    directorySize = 0;
  const now = new Date();
  const time =
    (now.getHours() << 11) | (now.getMinutes() << 5) | (now.getSeconds() >> 1);
  const date =
    ((now.getFullYear() - 1980) << 9) |
    ((now.getMonth() + 1) << 5) |
    now.getDate();
  for (const [index, file] of files.entries()) {
    signal.throwIfAborted();
    const safe = file.name.replace(/[^a-zA-Z0-9_.-]/g, "_").slice(0, 180);
    const name = new TextEncoder().encode(`${index + 1}-${safe}`);
    const header = new DataView(new ArrayBuffer(30));
    header.setUint32(0, 0x04034b50, true);
    header.setUint16(4, 20, true);
    header.setUint16(10, time, true);
    header.setUint16(12, date, true);
    header.setUint32(14, await crc32(file, signal), true);
    header.setUint32(18, file.size, true);
    header.setUint32(22, file.size, true);
    header.setUint16(26, name.length, true);
    bodies.push(header, name, file);

    const entry = new DataView(new ArrayBuffer(46));
    entry.setUint32(0, 0x02014b50, true);
    entry.setUint16(4, 20, true);
    new Uint8Array(entry.buffer, 6, 26).set(new Uint8Array(header.buffer, 4));
    entry.setUint32(42, offset, true);
    directory.push(entry, name);
    offset += header.byteLength + name.length + file.size;
    directorySize += entry.byteLength + name.length;
  }
  signal.throwIfAborted();
  const end = new DataView(new ArrayBuffer(22));
  end.setUint32(0, 0x06054b50, true);
  end.setUint16(8, files.length, true);
  end.setUint16(10, files.length, true);
  end.setUint32(12, directorySize, true);
  end.setUint32(16, offset, true);
  return new Blob([...bodies, ...directory, end], { type: "application/zip" });
}
