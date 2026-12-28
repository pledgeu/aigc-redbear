/** Browser pixel operations. Uploads, workflow state and task lifecycle stay with the caller. */

export const canvasToBlob = (canvas: HTMLCanvasElement, type = 'image/png') =>
  new Promise<Blob>((resolve, reject) => {
    canvas.toBlob((blob) => {
      if (blob) resolve(blob)
      else reject(new Error('切片编码失败'))
    }, type, .96)
  })

export const createOutpaintLockedImage = async (
  sourceBlob: Blob,
  generatedBlob: Blob,
  width: number,
  height: number,
  placement: { x: number; y: number; width: number; height: number }
) => {
  const [sourceBitmap, generatedBitmap] = await Promise.all([
    createImageBitmap(sourceBlob),
    createImageBitmap(generatedBlob)
  ])
  try {
    const canvas = document.createElement('canvas')
    canvas.width = width
    canvas.height = height
    const ctx = canvas.getContext('2d')
    if (!ctx) throw new Error('浏览器无法锁定扩图原图')
    ctx.imageSmoothingEnabled = true
    ctx.imageSmoothingQuality = 'high'
    ctx.drawImage(generatedBitmap, 0, 0, width, height)
    ctx.drawImage(
      sourceBitmap,
      Math.round(placement.x * width),
      Math.round(placement.y * height),
      Math.round(placement.width * width),
      Math.round(placement.height * height)
    )
    return await canvasToBlob(canvas)
  } finally {
    sourceBitmap.close()
    generatedBitmap.close()
  }
}

export const fitWaveSpeedOutpaintSize = (width: number, height: number) => {
  const scale = Math.min(1, 1536 / Math.max(width, height))
  const round = (value: number) => Math.max(256, Math.min(1536, Math.round(value * scale / 8) * 8))
  return { width: round(width), height: round(height) }
}

export const createTextReplacementMask = async (
  sourceBlob: Blob,
  bbox: { x: number; y: number; width: number; height: number }
) => {
  const bitmap = await createImageBitmap(sourceBlob)
  try {
    const canvas = document.createElement('canvas')
    canvas.width = bitmap.width
    canvas.height = bitmap.height
    const ctx = canvas.getContext('2d')
    if (!ctx) throw new Error('浏览器无法创建文字区域蒙版')
    ctx.fillStyle = '#000'
    ctx.fillRect(0, 0, canvas.width, canvas.height)
    const padX = Math.max(3, bbox.width * canvas.width * .08)
    const padY = Math.max(3, bbox.height * canvas.height * .16)
    const x = Math.max(0, bbox.x * canvas.width - padX)
    const y = Math.max(0, bbox.y * canvas.height - padY)
    const width = Math.min(canvas.width - x, bbox.width * canvas.width + padX * 2)
    const height = Math.min(canvas.height - y, bbox.height * canvas.height + padY * 2)
    ctx.fillStyle = '#fff'
    ctx.fillRect(x, y, width, height)
    return await canvasToBlob(canvas)
  } finally {
    bitmap.close()
  }
}

export const createMaskLockedImage = async (
  sourceBlob: Blob,
  generatedBlob: Blob,
  maskBlob: Blob
) => {
  const [sourceBitmap, generatedBitmap, maskBitmap] = await Promise.all([
    createImageBitmap(sourceBlob),
    createImageBitmap(generatedBlob),
    createImageBitmap(maskBlob)
  ])
  try {
    const width = sourceBitmap.width
    const height = sourceBitmap.height
    if (!width || !height) throw new Error('无法读取精准替换原图尺寸')

    const outputCanvas = document.createElement('canvas')
    outputCanvas.width = width
    outputCanvas.height = height
    const outputContext = outputCanvas.getContext('2d')
    if (!outputContext) throw new Error('浏览器无法创建精准替换画布')
    outputContext.drawImage(sourceBitmap, 0, 0)

    const editCanvas = document.createElement('canvas')
    editCanvas.width = width
    editCanvas.height = height
    const editContext = editCanvas.getContext('2d')
    if (!editContext) throw new Error('浏览器无法创建替换内容图层')
    editContext.imageSmoothingEnabled = true
    editContext.imageSmoothingQuality = 'high'
    editContext.drawImage(generatedBitmap, 0, 0, width, height)

    const maskCanvas = document.createElement('canvas')
    maskCanvas.width = width
    maskCanvas.height = height
    const maskContext = maskCanvas.getContext('2d', { willReadFrequently: true })
    if (!maskContext) throw new Error('浏览器无法读取精准替换蒙版')
    maskContext.drawImage(maskBitmap, 0, 0, width, height)
    const maskPixels = maskContext.getImageData(0, 0, width, height)
    for (let index = 0; index < maskPixels.data.length; index += 4) {
      const luminance = Math.max(
        maskPixels.data[index],
        maskPixels.data[index + 1],
        maskPixels.data[index + 2]
      )
      maskPixels.data[index] = 255
      maskPixels.data[index + 1] = 255
      maskPixels.data[index + 2] = 255
      maskPixels.data[index + 3] = Math.round(luminance * maskPixels.data[index + 3] / 255)
    }
    maskContext.putImageData(maskPixels, 0, 0)
    editContext.globalCompositeOperation = 'destination-in'
    editContext.drawImage(maskCanvas, 0, 0)
    outputContext.drawImage(editCanvas, 0, 0)
    return await canvasToBlob(outputCanvas)
  } finally {
    sourceBitmap.close()
    generatedBitmap.close()
    maskBitmap.close()
  }
}
