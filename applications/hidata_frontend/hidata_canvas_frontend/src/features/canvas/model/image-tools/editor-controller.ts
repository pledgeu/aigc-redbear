/** Editor, inpaint/outpaint and text replacement. Task transport is an injected port. */
import type { Ref } from 'vue'
import type { CanvasNode } from '../../../../entities/canvas/model/types'
import { canvasImageContentUrl, getNodeOutputUrl } from '../media-presentation'
import { loadImageProcessing } from '../../lib/image-processing-loader'
import type { ImageEditorTool } from '../optional-modules'
import type { Persistence, ImageIO, ImageDialog, ImageTaskPort } from './types'

type Options = Persistence & ImageTaskPort & Pick<ImageIO, 'fetchImageSourceBlob'> & {
  nodes: Ref<CanvasNode[]>
  imageEditor: Ref<ImageDialog & { initialTool: ImageEditorTool }>
  imageInpaint: Ref<ImageDialog & { mode: 'redraw' | 'erase' }>
  imageOutpaint: Ref<ImageDialog>
  imageFeatureBusyNodeId: Ref<string>
  expandedPromptNodeId: Ref<string>
  imageGridCutMenuNodeId: Ref<string>
  imagePrecisionEditResolution: string
  closeImageFeatureMenu: () => void
  notify: (message: string) => void
  isSessionActive: () => boolean
  ensureCanvasSkillsForAction: () => Promise<boolean>
  prepareImageSkillFeature: (source: CanvasNode, skillId: string, name: string,
    options?: { model?: string; resolution?: string; autoRun?: boolean }) => CanvasNode | undefined
  createProcessedImageNode: (source: CanvasNode, file: File, options: {
    name: string; width: number; height: number; featureType: string; processingLabel: string
  }) => CanvasNode
}

export const createImageEditorController = ({
  nodes, imageEditor, imageInpaint, imageOutpaint, imageFeatureBusyNodeId, expandedPromptNodeId,
  imageGridCutMenuNodeId, imagePrecisionEditResolution, closeImageFeatureMenu,
  fetchImageSourceBlob, notify, isSessionActive, ensureCanvasSkillsForAction,
  prepareImageSkillFeature, createProcessedImageNode, saveCanvasState, scheduleRemoteSave,
  runSpecializedImageTool, setImageFeaturePrompt, applySpecializedImageResult
}: Options) => {
  const openImageEditor = (node: CanvasNode, initialTool: ImageEditorTool = 'move') => {
    const src = getNodeOutputUrl(node)
    if (!src || imageFeatureBusyNodeId.value) return
    imageFeatureBusyNodeId.value = node.id
    expandedPromptNodeId.value = ''
    closeImageFeatureMenu()
    imageGridCutMenuNodeId.value = ''
    imageEditor.value = {
      visible: true,
      nodeId: node.id,
      sourceUrl: canvasImageContentUrl(src),
      sourceBlob: null,
      title: node.name || '图片',
      initialTool
    }
    void fetchImageSourceBlob(src).then((blob) => {
      if (imageEditor.value.visible && imageEditor.value.nodeId === node.id) {
        imageEditor.value.sourceBlob = blob
      }
    }).catch((error: any) => {
      if (imageEditor.value.visible && imageEditor.value.nodeId === node.id) {
        notify(error?.message || '图片编辑器载入失败')
      }
    }).finally(() => {
      if (imageFeatureBusyNodeId.value === node.id) imageFeatureBusyNodeId.value = ''
    })
  }

  const closeImageEditor = () => {
    imageEditor.value = { visible: false, nodeId: '', sourceUrl: '', sourceBlob: null, title: '', initialTool: 'move' }
  }

  const openImageEditorSpecialTool = (tool: 'redraw' | 'erase' | 'outpaint') => {
    const source = nodes.value.find((item) => item.id === imageEditor.value.nodeId)
    if (!source) return
    if (tool === 'outpaint') openImageOutpaint(source)
    else openImageInpaint(source, tool)
  }

  const openImageOutpaint = (node: CanvasNode) => {
    const src = getNodeOutputUrl(node)
    if (!src || imageFeatureBusyNodeId.value) return
    imageFeatureBusyNodeId.value = node.id
    closeImageFeatureMenu()
    imageGridCutMenuNodeId.value = ''
    imageOutpaint.value = {
      visible: true,
      nodeId: node.id,
      sourceUrl: src,
      sourceBlob: null,
      title: node.name || '图片'
    }
    void fetchImageSourceBlob(src).then((blob) => {
      if (imageOutpaint.value.visible && imageOutpaint.value.nodeId === node.id) {
        imageOutpaint.value.sourceBlob = blob
      }
    }).catch((error: any) => {
      if (imageOutpaint.value.visible && imageOutpaint.value.nodeId === node.id) {
        notify(error?.message || '扩图画布载入失败')
        closeImageOutpaint()
      }
    }).finally(() => {
      if (imageFeatureBusyNodeId.value === node.id) imageFeatureBusyNodeId.value = ''
    })
  }

  const closeImageOutpaint = () => {
    imageOutpaint.value = { visible: false, nodeId: '', sourceUrl: '', sourceBlob: null, title: '' }
  }

  const confirmImageOutpaint = async (payload: {
    prompt: string
    ratio: string
    width: number
    height: number
    placement: { x: number; y: number; width: number; height: number }
  }) => {
    const source = nodes.value.find((item) => item.id === imageOutpaint.value.nodeId)
    const sourceBlob = imageOutpaint.value.sourceBlob
    if (!source || !sourceBlob) {
      notify('原图尚未载入完成，请稍后再试')
      closeImageOutpaint()
      return
    }
    closeImageOutpaint()
    if (imageEditor.value.visible) closeImageEditor()
    if (!(await ensureCanvasSkillsForAction())) return
    const derived = prepareImageSkillFeature(source, 'outpaint', '智能扩图', {
      model: 'WaveSpeed Qwen Image Edit',
      resolution: imagePrecisionEditResolution
    })
    if (!derived) return
    derived.status = 'running'
    derived.data = {
      ...(derived.data || {}),
      generationStage: 'specialized_outpaint',
      processingLabel: '智能扩图处理中'
    }
    saveCanvasState()
    imageFeatureBusyNodeId.value = source.id
    try {
      const { fitWaveSpeedOutpaintSize } = await loadImageProcessing()
      const position = payload.placement
      const horizontal = position.x + position.width / 2 < .42
        ? '原图偏左，主要向右侧生成扩展内容'
        : position.x + position.width / 2 > .58
          ? '原图偏右，主要向左侧生成扩展内容'
          : '原图水平居中，向左右两侧生成扩展内容'
      const vertical = position.y + position.height / 2 < .42
        ? '原图偏上，主要向下方生成扩展内容'
        : position.y + position.height / 2 > .58
          ? '原图偏下，主要向上方生成扩展内容'
          : '原图垂直居中，向上下生成扩展内容'
      const prompt = [
        '执行真正的画布扩展（outpainting），不是把原图拉伸、放大、裁剪或重新构图。',
        `输出画布为 ${payload.width}×${payload.height}px，原图内容必须保持完整。`,
        `${horizontal}；${vertical}。`,
        '只补全新增区域；补全部分需连续延伸原图的透视、地平线、结构、纹理、光向、阴影、景深和色彩，边界无接缝。',
        '禁止缩放或移动原图主体，禁止复制主体、镜像填充、拉伸边缘、改变已有文字、五官、产品结构或原图裁切范围。',
        payload.prompt ? `用户对新增区域的描述：${payload.prompt}` : '请根据原图上下文自然补全新增区域。'
      ].filter(Boolean).join('\n')
      setImageFeaturePrompt(derived, prompt)
      derived.data = {
        ...(derived.data || {}),
        promptDraft: prompt,
        outpaintCanvas: {
          requestedRatio: payload.ratio,
          width: payload.width,
          height: payload.height,
          placement: { ...payload.placement },
          lockOriginalPixels: true
        }
      }
      saveCanvasState()
      scheduleRemoteSave()
      const providerSize = fitWaveSpeedOutpaintSize(payload.width, payload.height)
      const result = await runSpecializedImageTool({
        derived,
        tool: 'outpaint',
        imageBlob: sourceBlob,
        prompt,
        lockSource: sourceBlob,
        outpaintCanvas: { width: payload.width, height: payload.height, placement: payload.placement },
        size: `${providerSize.width}*${providerSize.height}`
      })
      await applySpecializedImageResult(
        derived,
        source,
        result,
        'outpainted',
        '智能扩图',
        {
          outpaintCanvas: {
            ...(derived.data?.outpaintCanvas || {}),
            lockOriginalPixels: true,
            providerWidth: providerSize.width,
            providerHeight: providerSize.height
          }
        }
      )
    } catch (error: any) {
      if (error?.imageToolPending || !isSessionActive()) return
      derived.status = 'failed'
      derived.error = error?.message || '扩图任务准备失败'
      notify(derived.error || '扩图任务准备失败')
      saveCanvasState()
      scheduleRemoteSave()
    } finally {
      imageFeatureBusyNodeId.value = ''
    }
  }

  const openImageInpaint = (node: CanvasNode, mode: 'redraw' | 'erase') => {
    const src = getNodeOutputUrl(node)
    if (!src || imageFeatureBusyNodeId.value) return
    imageFeatureBusyNodeId.value = node.id
    closeImageFeatureMenu()
    imageGridCutMenuNodeId.value = ''
    imageInpaint.value = {
      visible: true,
      nodeId: node.id,
      sourceUrl: src,
      sourceBlob: null,
      title: node.name || '图片',
      mode
    }
    void fetchImageSourceBlob(src).then((blob) => {
      if (imageInpaint.value.visible && imageInpaint.value.nodeId === node.id) {
        imageInpaint.value.sourceBlob = blob
      }
    }).catch((error: any) => {
      if (imageInpaint.value.visible && imageInpaint.value.nodeId === node.id) {
        notify(error?.message || '局部编辑器载入失败')
        closeImageInpaint()
      }
    }).finally(() => {
      if (imageFeatureBusyNodeId.value === node.id) imageFeatureBusyNodeId.value = ''
    })
  }

  const closeImageInpaint = () => {
    imageInpaint.value = {
      visible: false,
      nodeId: '',
      sourceUrl: '',
      sourceBlob: null,
      title: '',
      mode: 'redraw'
    }
  }

  const confirmImageInpaint = async (payload: {
    prompt: string
    width: number
    height: number
    maskBlob: Blob
    guideBlob: Blob
  }) => {
    const source = nodes.value.find((item) => item.id === imageInpaint.value.nodeId)
    const mode = imageInpaint.value.mode
    const sourceBlob = imageInpaint.value.sourceBlob
    if (!source || !sourceBlob) {
      notify('原图尚未载入完成，请稍后再试')
      closeImageInpaint()
      return
    }
    closeImageInpaint()
    if (imageEditor.value.visible) closeImageEditor()
    const skillId = mode === 'erase' ? 'smart-erase' : 'local-redraw'
    const featureName = mode === 'erase' ? '局部擦除' : '局部重绘'
    if (!(await ensureCanvasSkillsForAction())) return
    const derived = prepareImageSkillFeature(source, skillId, featureName, {
      model: mode === 'erase'
        ? 'WaveSpeed Image Eraser'
        : 'WaveSpeed Qwen Image Edit',
      resolution: imagePrecisionEditResolution
    })
    if (!derived) return
    derived.status = 'running'
    derived.data = {
      ...(derived.data || {}),
      generationStage: 'specialized_inpaint',
      processingLabel: `${featureName}处理中`
    }
    saveCanvasState()
    imageFeatureBusyNodeId.value = source.id
    try {
      const token = String(derived.inputs?.prompt || '')
      const operation = mode === 'erase'
        ? '移除蒙版范围内的内容，并依据周围结构自然补全被遮挡的背景。'
        : `只在蒙版范围内生成或替换以下内容：${payload.prompt}`
      const prompt = [
        token,
        '执行严格的局部图像编辑（inpainting）。',
        mode === 'erase'
          ? '白色蒙版区域是唯一允许擦除与补全的范围。'
          : '图片中的半透明蓝色笔触仅用于标识允许编辑的位置，输出中必须完全移除蓝色标记。',
        operation,
        mode === 'erase' && payload.prompt ? `背景补全要求：${payload.prompt}` : '',
        '编辑结果必须与蒙版边缘外的透视、景深、光线、阴影、色彩和纹理无缝融合。不得修改黑色蒙版区域，不得改变画面尺寸、构图、未选中的人物、文字、产品结构或背景，也不得留下蓝色标记、蒙版痕迹、接缝、水印和乱码。',
      ].filter(Boolean).join('\n')
      setImageFeaturePrompt(derived, prompt)
      derived.data = {
        ...(derived.data || {}),
        promptDraft: prompt,
        inpaint: {
          mode,
          width: payload.width,
          height: payload.height,
          replacementContent: payload.prompt,
          lockOutsideMask: true
        }
      }
      saveCanvasState()
      scheduleRemoteSave()
      const result = await runSpecializedImageTool({
        derived,
        tool: mode === 'erase' ? 'erase' : 'edit-qwen',
        imageBlob: mode === 'erase' ? sourceBlob : payload.guideBlob,
        maskBlob: mode === 'erase' ? payload.maskBlob : undefined,
        lockSource: sourceBlob,
        lockMask: payload.maskBlob,
        prompt
      })
      await applySpecializedImageResult(
        derived,
        source,
        result,
        mode === 'erase' ? 'erased' : 'redrawn',
        featureName,
        {
          inpaint: {
            ...(derived.data?.inpaint || {}),
            lockOutsideMask: true,
            specializedTool: mode === 'erase' ? 'image-eraser' : 'qwen-image-edit'
          }
        }
      )
    } catch (error: any) {
      if (error?.imageToolPending || !isSessionActive()) return
      derived.status = 'failed'
      derived.error = error?.message || `${featureName}任务准备失败`
      notify(derived.error || `${featureName}任务准备失败`)
      saveCanvasState()
      scheduleRemoteSave()
    } finally {
      imageFeatureBusyNodeId.value = ''
    }
  }

  const saveImageEditorResult = (payload: { blob: Blob; width: number; height: number }) => {
    const source = nodes.value.find((item) => item.id === imageEditor.value.nodeId)
    if (!source) {
      closeImageEditor()
      return
    }
    const baseName = String(source.name || 'Image').replace(/\.[^.]+$/, '')
    const file = new File([payload.blob], `${baseName}-edited.png`, { type: 'image/png' })
    createProcessedImageNode(source, file, {
      name: `${baseName} 编辑结果`,
      width: payload.width,
      height: payload.height,
      featureType: 'editor',
      processingLabel: '本地图片编辑'
    })
    closeImageEditor()
  }

  const replaceRecognizedImageText = async (payload: {
    originalText: string
    replacementText: string
    bbox: { x: number; y: number; width: number; height: number }
  }) => {
    const source = nodes.value.find((item) => item.id === imageEditor.value.nodeId)
    if (!source || imageFeatureBusyNodeId.value) return
    if (source.status === 'uploading' || source.data?.uploadPending) {
      notify('图片仍在保存，保存完成后即可替换文字')
      return
    }
    const originalText = payload.originalText.trim()
    const replacementText = payload.replacementText.trim()
    if (!replacementText || (originalText && originalText === replacementText)) return
    const centerX = payload.bbox.x + payload.bbox.width / 2
    const centerY = payload.bbox.y + payload.bbox.height / 2
    const horizontal = centerX < .34 ? '左侧' : centerX > .66 ? '右侧' : '中间'
    const vertical = centerY < .34 ? '上方' : centerY > .66 ? '下方' : '中部'
    let sourceBlob: Blob
    try {
      sourceBlob = imageEditor.value.sourceBlob
        || await fetchImageSourceBlob(getNodeOutputUrl(source))
    } catch (error: any) {
      if (error?.imageToolPending || !isSessionActive()) return
      notify(error?.message || '原图读取失败，请稍后重试')
      return
    }
    if (!(await ensureCanvasSkillsForAction())) return
    const derived = prepareImageSkillFeature(source, 'quick-image-edit', '精准编辑', {
      model: 'WaveSpeed Qwen Image Edit',
      resolution: imagePrecisionEditResolution
    })
    if (!derived) return
    closeImageEditor()
    const token = String(derived.inputs?.prompt || '')
    const replacementInstruction = originalText
      ? `将该区域中的原文字“${originalText}”准确替换为“${replacementText}”。`
      : `擦除该区域中的现有文字，并准确写入“${replacementText}”。`
    const instruction = [
      token,
      '执行严格的图片文字替换，只允许修改指定的文字区域。',
      `目标位于图片${vertical}${horizontal}，归一化区域为 x=${payload.bbox.x.toFixed(3)}, y=${payload.bbox.y.toFixed(3)}, width=${payload.bbox.width.toFixed(3)}, height=${payload.bbox.height.toFixed(3)}。`,
      replacementInstruction,
      '必须准确拼写替换后的文字，保持原文字的字体风格、字重、字号、行距、排版、透视、颜色、光照、阴影和材质，并自然修复原文字底部背景。',
      '除这一处文字外，图片尺寸、构图、人物、产品、背景、其他文字以及所有未选择区域必须保持不变。禁止新增文字、乱码、水印或改变其他内容。'
    ].join('\n')
    setImageFeaturePrompt(derived, instruction)
    derived.data = {
      ...(derived.data || {}),
      promptDraft: instruction,
      processingLabel: '精准编辑',
      textReplacement: {
        originalText,
        replacementText,
        bbox: { ...payload.bbox }
      }
    }
    derived.status = 'running'
    derived.data = {
      ...(derived.data || {}),
      generationStage: 'specialized_text_edit'
    }
    imageFeatureBusyNodeId.value = source.id
    saveCanvasState()
    scheduleRemoteSave()
    try {
      const {
        createTextReplacementMask
      } = await loadImageProcessing()
      const maskBlob = await createTextReplacementMask(sourceBlob, payload.bbox)
      const result = await runSpecializedImageTool({
        derived,
        tool: 'edit-qwen',
        imageBlob: sourceBlob,
        prompt: instruction,
        lockSource: sourceBlob,
        lockMask: maskBlob
      })
      await applySpecializedImageResult(
        derived,
        source,
        result,
        'text-edited',
        '精准编辑',
        {
          textReplacement: {
            ...(derived.data?.textReplacement || {}),
            lockOutsideSelection: true
          }
        }
      )
    } catch (error: any) {
      if (error?.imageToolPending || !isSessionActive()) return
      derived.status = 'failed'
      derived.error = error?.message || '文字替换失败'
      notify(derived.error || '文字替换失败')
      saveCanvasState()
      scheduleRemoteSave()
    } finally {
      imageFeatureBusyNodeId.value = ''
    }
  }

  return { openImageEditor, closeImageEditor, openImageEditorSpecialTool, openImageOutpaint, closeImageOutpaint, confirmImageOutpaint, openImageInpaint, closeImageInpaint, confirmImageInpaint, saveImageEditorResult, replaceRecognizedImageText }
}
