export const createMaskLockedImage = async (
  sourceBlob: Blob,
  generatedBlob: Blob,
  maskBlob: Blob,
) => {
  const [sourceBitmap, generatedBitmap, maskBitmap] = await Promise.all([
    createImageBitmap(sourceBlob),
    createImageBitmap(generatedBlob),
    createImageBitmap(maskBlob),
  ]);
  try {
    const width = sourceBitmap.width;
    const height = sourceBitmap.height;
    if (!width || !height) throw new Error("无法读取精准替换原图尺寸");
    if (maskBitmap.width !== width || maskBitmap.height !== height)
      throw new Error("精准蒙版尺寸必须与原图一致");

    const outputCanvas = document.createElement("canvas");
    outputCanvas.width = width;
    outputCanvas.height = height;
    const outputContext = outputCanvas.getContext("2d");
    if (!outputContext) throw new Error("浏览器无法创建精准替换画布");
    outputContext.drawImage(sourceBitmap, 0, 0);

    const editCanvas = document.createElement("canvas");
    editCanvas.width = width;
    editCanvas.height = height;
    const editContext = editCanvas.getContext("2d");
    if (!editContext) throw new Error("浏览器无法创建替换内容图层");
    editContext.imageSmoothingEnabled = true;
    editContext.imageSmoothingQuality = "high";
    editContext.drawImage(generatedBitmap, 0, 0, width, height);

    const maskCanvas = document.createElement("canvas");
    maskCanvas.width = width;
    maskCanvas.height = height;
    const maskContext = maskCanvas.getContext("2d", {
      willReadFrequently: true,
    });
    if (!maskContext) throw new Error("浏览器无法读取精准替换蒙版");
    maskContext.drawImage(maskBitmap, 0, 0, width, height);
    const maskPixels = maskContext.getImageData(0, 0, width, height);
    for (let index = 0; index < maskPixels.data.length; index += 4) {
      const luminance = Math.max(
        maskPixels.data[index],
        maskPixels.data[index + 1],
        maskPixels.data[index + 2],
      );
      maskPixels.data[index] = 255;
      maskPixels.data[index + 1] = 255;
      maskPixels.data[index + 2] = 255;
      maskPixels.data[index + 3] = Math.round(
        (luminance * maskPixels.data[index + 3]) / 255,
      );
    }
    maskContext.putImageData(maskPixels, 0, 0);
    editContext.globalCompositeOperation = "destination-in";
    editContext.drawImage(maskCanvas, 0, 0);
    outputContext.drawImage(editCanvas, 0, 0);
    return await new Promise<Blob>((resolve, reject) =>
      outputCanvas.toBlob(
        (blob) =>
          blob ? resolve(blob) : reject(new Error("精准图片合成失败")),
        "image/png",
      ),
    );
  } finally {
    sourceBitmap.close();
    generatedBitmap.close();
    maskBitmap.close();
  }
};
