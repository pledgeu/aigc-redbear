/** Grid slicing and bounded tile uploads; no generation/model responsibilities. */
import type { Ref } from 'vue'
import type { CanvasNode, CanvasEdge } from '../../../../entities/canvas/model/types'
import { getNodeOutputUrl, previewRatio } from '../media-presentation'
import { getCanvasNodeSize as getNodeSize, fitMediaNodeSize } from '../canvas-geometry'
import { createId } from '../../lib/identity'
import { loadImageProcessing } from '../../lib/image-processing-loader'
import type { Persistence, ImageIO, CreateNode } from './types'

type Options = Persistence & Pick<ImageIO, 'fetchImageSourceBlob' | 'getMediaOutputs'> & {
  nodes: Ref<CanvasNode[]>
  edges: Ref<CanvasEdge[]>
  selectedNodeId: Ref<string>
  selectedEdgeId: Ref<string>
  activeNodePrompt: Ref<string>
  imageGridCutMenuNodeId: Ref<string>
  imageGridCutSelection: Ref<{ rows: number; columns: number }>
  imageGridCutHover: Ref<{ rows: number; columns: number }>
  imageGridCutBusyNodeId: Ref<string>
  closeNodeMenus: () => void
  closeImageFeatureMenu: () => void
  closePromptMenus: () => void
  replaceLocalMediaWithUploaded: (node: CanvasNode, file: File) => Promise<void>
  markCanvasUploadFailed: (node: CanvasNode, message: string) => void
  notify: (message: string) => void
  createNode: CreateNode
  getPrimaryOutput: (node: CanvasNode) => string
  inferTargetInput: (source: CanvasNode, target: CanvasNode) => string
}

export const createImageGridCutController = ({
  nodes, edges, selectedNodeId, selectedEdgeId, activeNodePrompt, imageGridCutMenuNodeId,
  imageGridCutSelection, imageGridCutHover, imageGridCutBusyNodeId, closeNodeMenus,
  closeImageFeatureMenu, closePromptMenus, replaceLocalMediaWithUploaded, markCanvasUploadFailed,
  notify, createNode, getPrimaryOutput, inferTargetInput, saveCanvasState, scheduleRemoteSave,
  fetchImageSourceBlob, getMediaOutputs
}: Options) => {
  const toggleImageGridCutMenu = (node: CanvasNode) => {
    const opening = imageGridCutMenuNodeId.value !== node.id
    closeNodeMenus()
    closeImageFeatureMenu()
    closePromptMenus()
    imageGridCutMenuNodeId.value = opening ? node.id : ''
    imageGridCutHover.value = { rows: 0, columns: 0 }
    if (opening) {
      selectedNodeId.value = node.id
      selectedEdgeId.value = ''
    }
  }

  const selectImageGridCutSize = (rows: number, columns: number) => {
    imageGridCutSelection.value = {
      rows: Math.max(1, Math.min(8, Math.round(rows))),
      columns: Math.max(1, Math.min(8, Math.round(columns)))
    }
    imageGridCutHover.value = { rows: 0, columns: 0 }
  }

  const previewImageGridCutSize = (rows: number, columns: number) => {
    imageGridCutHover.value = { rows, columns }
  }

  const clearImageGridCutPreview = () => {
    imageGridCutHover.value = { rows: 0, columns: 0 }
  }

  const isImageGridCutCellActive = (row: number, column: number) => {
    const preview = imageGridCutHover.value.rows && imageGridCutHover.value.columns
      ? imageGridCutHover.value
      : imageGridCutSelection.value
    return row <= preview.rows && column <= preview.columns
  }

  const uploadGridCutTiles = async (items: Array<{ node: CanvasNode; file: File }>) => {
    let failedCount = 0
    // Register EVERY file immediately. The upload outbox already bounds network
    // concurrency; an outer queue leaves visible tiles without an IndexedDB
    // backup/recovery ID until earlier requests finish.
    await Promise.all(items.map(async ({ node, file }) => {
      try {
        await replaceLocalMediaWithUploaded(node, file)
      } catch {
        failedCount += 1
        markCanvasUploadFailed(node, '切片保存失败，请重新上传')
      }
    }))
    saveCanvasState()
    scheduleRemoteSave()
    if (failedCount) {
      notify(`切片已生成，其中 ${failedCount} 张暂未保存，请检查网络后重试`)
    }
  }

  const restoringTiles = new Set<string>()
  const recoverySource = (node: CanvasNode) => {
    const source = nodes.value.find(item => item.id === node.data?.gridCutSourceId)
    const saved = String(node.data?.gridCutSourceUrl || '')
    return saved && !/^(blob|data):/i.test(saved) ? saved : String((source && getNodeOutputUrl(source)) || '')
  }
  const canRestoreGridCutTile = (node: CanvasNode) => {
    const d = node.data || {}
    return node.type === 'image' && node.status === 'failed' && !getNodeOutputUrl(node)
      && Boolean(d.uploadPending && d.gridCutSourceId && recoverySource(node))
      && [d.gridCutRows, d.gridCutColumns, d.gridCutRow, d.gridCutColumn].every(n => Number.isInteger(n) && n >= 1 && n <= 8)
      && d.gridCutRow <= d.gridCutRows && d.gridCutColumn <= d.gridCutColumns
  }
  const restoreGridCutTile = async (node: CanvasNode) => {
    if (!canRestoreGridCutTile(node) || restoringTiles.has(node.id)) return
    restoringTiles.add(node.id)
    const sourceUrl = recoverySource(node)
    const identity = node.data?.uploadRecoveryId
    let expectedIdentity = identity
    let bitmap: ImageBitmap | null = null
    try {
      const { canvasToBlob } = await loadImageProcessing()
      bitmap = await createImageBitmap(await fetchImageSourceBlob(sourceUrl))
      const d = node.data || {}
      const x = Math.round((d.gridCutColumn - 1) * bitmap.width / d.gridCutColumns)
      const y = Math.round((d.gridCutRow - 1) * bitmap.height / d.gridCutRows)
      const width = Math.max(1, Math.round(d.gridCutColumn * bitmap.width / d.gridCutColumns) - x)
      const height = Math.max(1, Math.round(d.gridCutRow * bitmap.height / d.gridCutRows) - y)
      const canvas = document.createElement('canvas')
      canvas.width = width
      canvas.height = height
      const context = canvas.getContext('2d')
      if (!context) throw new Error('浏览器无法恢复图片切片')
      context.drawImage(bitmap, x, y, width, height, 0, 0, width, height)
      const file = new File([await canvasToBlob(canvas)], d.fileName || `${node.name}.png`, { type: 'image/png' })
      // A late restore cannot resurrect a deleted node or replace a newer upload.
      if (!nodes.value.includes(node) || node.data?.uploadRecoveryId !== identity || !canRestoreGridCutTile(node) || recoverySource(node) !== sourceUrl) return
      const src = URL.createObjectURL(file)
      node.data = { ...d, src, gridCutSourceUrl: sourceUrl, uploadPending: true }
      node.outputUrl = src
      node.outputs = { ...node.outputs, ...getMediaOutputs('image', src) }
      node.status = 'uploading'
      node.error = undefined
      const upload = replaceLocalMediaWithUploaded(node, file)
      expectedIdentity = node.data?.uploadRecoveryId
      await upload
      saveCanvasState()
      scheduleRemoteSave()
    } catch {
      if (nodes.value.includes(node) && node.data?.uploadRecoveryId === expectedIdentity) markCanvasUploadFailed(node, '切片恢复失败，请检查原图和网络后重试')
    } finally {
      bitmap?.close()
      restoringTiles.delete(node.id)
    }
  }

  const splitImageNodeToGrid = async (node: CanvasNode) => {
    const src = getNodeOutputUrl(node)
    if (!src || imageGridCutBusyNodeId.value) return
    const rows = imageGridCutSelection.value.rows
    const columns = imageGridCutSelection.value.columns
    imageGridCutBusyNodeId.value = node.id
    let bitmap: ImageBitmap | null = null
    try {
      const { canvasToBlob } = await loadImageProcessing()
      const sourceBlob = await fetchImageSourceBlob(src)
      bitmap = await createImageBitmap(sourceBlob)
      if (!bitmap.width || !bitmap.height) throw new Error('无法读取图片尺寸')

      const sourceSize = getNodeSize(node)
      const tileWidth = Math.max(1, Math.round(bitmap.width / columns))
      const tileHeight = Math.max(1, Math.round(bitmap.height / rows))
      const tileDisplaySize = fitMediaNodeSize(tileWidth / tileHeight) || { width: 390, height: 390 }
      const startX = node.x + sourceSize.width + 120
      const startY = node.y
      const pendingTiles: Array<{ node: CanvasNode; file: File }> = []
      const newEdges: CanvasEdge[] = []
      const baseName = String(node.name || 'Image').replace(/\.[^.]+$/, '')

      for (let row = 0; row < rows; row += 1) {
        const sourceY = Math.round(row * bitmap.height / rows)
        const sourceBottom = Math.round((row + 1) * bitmap.height / rows)
        for (let column = 0; column < columns; column += 1) {
          const sourceX = Math.round(column * bitmap.width / columns)
          const sourceRight = Math.round((column + 1) * bitmap.width / columns)
          const width = Math.max(1, sourceRight - sourceX)
          const height = Math.max(1, sourceBottom - sourceY)
          const canvas = document.createElement('canvas')
          canvas.width = width
          canvas.height = height
          const context = canvas.getContext('2d')
          if (!context) throw new Error('浏览器无法创建图片切片')
          context.drawImage(bitmap, sourceX, sourceY, width, height, 0, 0, width, height)
          const blob = await canvasToBlob(canvas)
          const order = row * columns + column + 1
          const fileName = `${baseName}-${rows}x${columns}-${String(order).padStart(2, '0')}.png`
          const file = new File([blob], fileName, { type: 'image/png' })
          const localUrl = URL.createObjectURL(file)
          const newNode = createNode('image', startX + column * (tileDisplaySize.width + 42), startY + row * (tileDisplaySize.height + 72), {
            id: createId('image-grid-cut'),
            name: `${baseName} ${row + 1}-${column + 1}`,
            outputUrl: localUrl,
            outputs: getMediaOutputs('image', localUrl),
            status: 'uploading',
            config: {
              ...node.config,
              ratio: previewRatio(width, height, node.config?.ratio || '1:1')
            },
            data: {
              src: localUrl,
              fileName,
              mime: 'image/png',
              fileSize: file.size,
              mediaWidth: width,
              mediaHeight: height,
              uploadPending: true,
              gridCutSourceId: node.id,
              gridCutSourceUrl: src,
              gridCutRows: rows,
              gridCutColumns: columns,
              gridCutRow: row + 1,
              gridCutColumn: column + 1,
              processingLabel: `${rows}×${columns} 宫格切分`
            }
          })
          pendingTiles.push({ node: newNode, file })
          newEdges.push({
            id: createId('edge'),
            source: node.id,
            target: newNode.id,
            sourceOutput: getPrimaryOutput(node),
            targetInput: inferTargetInput(node, newNode)
          })
        }
      }

      nodes.value.push(...pendingTiles.map((item) => item.node))
      edges.value.push(...newEdges)
      selectedNodeId.value = pendingTiles[0]?.node.id || node.id
      selectedEdgeId.value = ''
      activeNodePrompt.value = ''
      imageGridCutMenuNodeId.value = ''
      saveCanvasState()
      scheduleRemoteSave()
      void uploadGridCutTiles(pendingTiles)
    } catch (error: any) {
      notify(error?.message || '宫格切分失败，请稍后重试')
    } finally {
      bitmap?.close()
      imageGridCutBusyNodeId.value = ''
    }
  }

  return { canRestoreGridCutTile, restoreGridCutTile, toggleImageGridCutMenu, selectImageGridCutSize, previewImageGridCutSize, clearImageGridCutPreview, isImageGridCutCellActive, splitImageNodeToGrid }
}
