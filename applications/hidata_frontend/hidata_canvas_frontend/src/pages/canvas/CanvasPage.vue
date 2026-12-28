<template>
  <VideoEditor
    v-if="isVideoEditorMode"
    :project-title="canvasTitle"
    :workflow-id="currentWorkflowId"
    :initial-node-id="videoEditorResolvedInitialNodeId"
    :assets="videoEditorAssets"
    @back="closeVideoEditor"
    @exported="handleVideoEditorExported"
  />
  <div v-else class="canvas-page" @wheel.capture="handleCanvasWheel">
    <CanvasShareDialog v-if="shareTarget" :title="shareTarget.title" :node-id="shareTarget.nodeId" :prepare="prepareCanvasShare" @close="shareTarget = null" />
    <MediaTrimDialog v-if="mediaTrimSource" :url="mediaTrimSource.url" :kind="mediaTrimSource.kind" :title="mediaTrimSource.title" @close="mediaTrimSource = null" @complete="finishMediaTrim" />
    <ImageCollageModal v-if="collageSourceId" :images="collageImages" :initial-id="collageSourceId" :read-image="fetchImageSourceBlob" @close="collageSourceId = ''" @save="saveImageCollage" />
    <div
      class="canvas-stage tapflow-canvas"
      :inert="(canvasHydrating && !canvasLocalReady) || canvasHistoryOpen || historyRestoring"
      :class="{
        'is-space-panning': isCanvasPanMode,
        'has-multi-selection': selectedNodeIds.length > 1,
        'is-reference-picking': !!referencePickingTargetId || !!portraitUploadPickingTargetId,
        'is-video-merge-picking': videoMergePicker.visible
      }"
      :style="stageStyle"
      @dragover.prevent
      @drop.prevent="handleCanvasFileDrop"
      @dblclick="handleCanvasDoubleClick"
      @mousedown="handleCanvasMouseDown"
      @pointerdown="startCanvasPan"
      @pointerdown.capture="captureCanvasPan"
    >
      <div v-if="selectionBox.visible" class="canvas-selection-box" :style="selectionBoxStyle"></div>
      <template v-if="selectionBounds && !selectionBox.visible">
        <div class="canvas-multi-selection-frame" :style="multiSelectionStyle" aria-hidden="true"></div>
        <div class="canvas-selection-toolbar" :style="selectionToolbarStyle" role="toolbar" :aria-label="`已选择 ${selectedNodeIds.length} 个节点`" @pointerdown.stop @mousedown.stop @click.stop>
          <el-dropdown v-if="!reviewReadOnly" trigger="click" placement="bottom-start" popper-class="canvas-arrange-popper" @command="arrangeSelectedNodes">
            <button type="button" title="整理所选节点"><el-icon><Operation /></el-icon>整理</button>
            <template #dropdown>
              <el-dropdown-menu @pointerdown.stop @mousedown.stop @click.stop>
                <el-dropdown-item command="grid"><span class="canvas-arrange-icon is-grid" aria-hidden="true"><i v-for="cell in 9" :key="cell"></i></span>网格排列</el-dropdown-item>
                <el-dropdown-item command="horizontal"><span class="canvas-arrange-icon is-horizontal" aria-hidden="true"><i v-for="cell in 3" :key="cell"></i></span>横向排列</el-dropdown-item>
                <el-dropdown-item command="vertical"><span class="canvas-arrange-icon is-vertical" aria-hidden="true"><i v-for="cell in 3" :key="cell"></i></span>纵向排列</el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
          <button type="button" :disabled="mediaDownload.active || !selectedDownloadableNodes.length" @click="downloadSelectedNodes"><el-icon><Download /></el-icon>{{ mediaDownload.active ? '下载中…' : '批量下载' }}</button>
          <button v-if="!reviewReadOnly" type="button" @click="selectionIsGrouped ? ungroupSelectedNodes() : groupSelectedNodes()"><el-icon><Box /></el-icon>{{ selectionIsGrouped ? '取消分组' : '创建分组' }}</button>
        </div>
        <div v-if="!reviewReadOnly" class="canvas-selection-add" :style="selectionAddStyle" @pointerdown.stop @mousedown.stop @click.stop>
          <button class="canvas-selection-add-button" type="button" aria-label="从所选节点创建参考节点" :aria-expanded="selectionReferenceMenuOpen" title="以所选节点为参考，新建节点" @click="selectionReferenceMenuOpen = !selectionReferenceMenuOpen">+</button>
          <div v-if="selectionReferenceMenuOpen" class="canvas-selection-create-menu">
            <p>使用 {{ selectedNodeIds.length }} 个节点作为参考</p>
            <button type="button" @click="createNodeFromSelection('image')"><el-icon><Picture /></el-icon>新建图片节点</button>
            <button type="button" @click="createNodeFromSelection('video')"><el-icon><VideoCamera /></el-icon>新建视频节点</button>
          </div>
        </div>
      </template>
      <div class="canvas-board tapflow-board" :style="boardStyle">
        <div v-for="group in canvasNodeGroups" :key="group.id" class="canvas-node-group" :style="getCanvasGroupStyle(group)">
          <button type="button" class="canvas-node-group-label" title="选择整个分组" @pointerdown.stop @mousedown.stop @click.stop="selectCanvasGroup(group)">{{ group.name }} · {{ group.nodes.length }}</button>
        </div>

        <!-- Edges SVG Layer -->
        <svg v-if="edgesVisible" class="canvas-edges tapflow-lines" style="position: absolute; top: 0; left: 0; width: 100%; height: 100%; overflow: visible; pointer-events: auto;">
          <path v-if="overviewEdgePath" :d="overviewEdgePath" style="filter:none; pointer-events:none" />
          <g
            v-for="{ edge, path } in visibleEdges"
            :key="edge.id"
          >
            <path
              v-if="!overviewEdgePath || selectedEdgeId === edge.id"
              :d="path"
              fill="none"
              :class="{ 'is-selected': selectedEdgeId === edge.id }"
              stroke="rgba(238,238,238,.6)"
              stroke-width="5"
              stroke-linecap="round"
              pointer-events="none"
            />
            <path
              data-tap-edge-hit
              :d="path"
              fill="none"
              stroke="transparent"
              stroke-width="48"
              stroke-linecap="round"
              pointer-events="stroke"
              @mousedown.stop
              @pointerdown.stop
              @click.stop="selectEdge(edge.id)"
              @dblclick.stop="openEdgeMenu(edge, $event)"
            />
          </g>
          <path
            ref="connectingEdgePathRef"
            pointer-events="none"
            fill="none"
            stroke="rgba(84,201,255,.92)"
            stroke-width="5"
            stroke-linecap="round"
            stroke-dasharray="10 8"
          />
        </svg>

        <!-- Nodes -->
        <article
          v-for="node in visibleCanvasNodes"
          :key="node.id"
          class="tap-node"
          :class="[
            'tap-node-' + node.type,
            isOverviewNode(node) ? 'tap-overview' : {
              'is-selected': selectedIds.has(node.id),
              'is-dragging': isNodeDragging(node.id),
              'is-running': node.status === 'running',
              'is-failed': node.status === 'failed',
              'is-image-layer': node.data?.imageFeatureType === 'layers',
              'has-image-refs': getReferenceCount(node) > 0,
              'is-reference-candidate': isReferencePickCandidate(node) || isPortraitUploadPickCandidate(node),
              'is-reference-target': referencePickingTargetId === node.id || portraitUploadPickingTargetId === node.id,
              'is-video-merge-candidate': videoMergePicker.visible && isVideoMergeCandidate(node),
              'is-video-merge-selected': videoMergePicker.visible && getVideoMergeOrder(node.id) > 0,
              'is-video-merge-result': isVideoMergeResult(node),
              'is-video-edit-task': isVideoEditNode(node)
            }
          ]"
          :data-node-id="node.id"
          :data-node-status="node.status"
          :data-generation-stage="generationStage(node)"
          :data-upload-pending="node.data?.uploadPending ? 'true' : 'false'"
          :style="getNodeStyle(node)"
          @pointerdown.capture="captureNodePointerDown($event, node.id)"
          @pointerdown.stop="startNodeDrag($event, node.id)"
          @click.stop="handleNodeClick(node.id, $event)"
        >
          <div v-if="isOverviewNode(node)" class="tap-overview-body" :title="node.name" :style="overviewNodeSize(node)">
            <img v-if="node.type === 'image' && getNodeOutputUrl(node) && isNodeMediaNearViewport(node)"
              :key="getNodeCanvasThumbnailUrl(node)" v-canvas-image="imageQueue" :data-canvas-src="getNodeCanvasThumbnailUrl(node)"
              alt="" data-local-asset :data-canvas-thumbnail="getNodeCanvasThumbnailUrl(node) !== getNodeOutputUrl(node) ? '' : undefined"
              draggable="false" decoding="async" @load="handleMediaMetadataLoaded(node, $event)" @error="handleMediaLoadError(node, $event)">
            <span v-else>{{ node.name || (node.type === 'image' ? '图片' : '文本') }}</span>
          </div>
          <template v-else>
          <span
            v-if="videoMergePicker.visible && getVideoMergeOrder(node.id)"
            class="canvas-video-merge-order"
          >{{ getVideoMergeOrder(node.id) }}</span>
          <div v-if="node.status === 'running' && generationStage(node) === 'reconciliation_required'
            && (node.data?.characterSheet || !['image', 'video'].includes(node.type))" class="tap-generation-overlay" role="status">
            <strong>{{ getNodeStatusText(node) }}</strong>
            <span>{{ getNodeGenerationStatusDetail(node) }}</span>
          </div>
          <!-- Input Port -->
          <div
            v-if="getNodeInputs(node.type).length"
            class="tap-node-port tap-port tap-port-left tap-port-in"
            data-tap-port="in"
            :data-port-name="getPrimaryInput(node)"
          >+</div>

          <!-- Output Port -->
          <div v-if="getNodeOutputs(node.type).length" class="tap-node-port tap-port tap-port-right tap-port-out" data-tap-port="out"
               @pointerdown.stop="startEdgeConnect($event, node.id, getPrimaryOutput(node), 'out')"
               @click.stop="openReferenceMenu($event, node.id)">+</div>

          <div
            v-if="(node.type === 'video' || node.type === 'image' || node.type === 'music')
              && (!getNodeOutputUrl(node) || (node.status === 'failed' && node.data?.uploadPending))
              && node.status !== 'running' && !isVideoMergeResult(node) && !isElementReplacement(node)"
            class="tap-node-source-actions"
            :class="{
              'is-docked-inside': isImageToolbarDockedInside(node)
            }"
            @pointerdown.stop
            @click.stop
          >
            <button class="tap-node-upload-pill" type="button" @click.stop="uploadImages(node.id, node.type === 'music' ? 'audio' : 'media')" data-review-write>
              <el-icon><Upload /></el-icon>
              <span>{{ getNodeOutputUrl(node) ? '重新上传' : '上传' }}</span>
            </button>
            <button v-if="canvasAssetLibraryEntryEnabled" class="tap-node-asset-pill" type="button" @click.stop="openAssetLibrary(node.id)">
              <el-icon><Folder /></el-icon>
              <span>从资产库选择</span>
            </button>
          </div>

          <div
            v-if="node.type === 'video' && !isElementReplacement(node) && getNodeOutputUrl(node) && selectedNodeIds.length === 1 && selectedNodeId === node.id && editingNodeNameId !== node.id && node.status !== 'running'"
            class="tap-node-image-tools tap-node-video-tools"
            :style="{ ...getNodeToolbarStyle(node), '--image-feature-ui-scale': String(getImageFeatureUiScale()) }"
            @pointerdown.stop @mousedown.stop @click.stop
          >
            <button class="tap-image-tool-labeled" type="button" aria-label="编辑视频" @click.stop="openVideoEditor(node)" data-review-write>
              <el-icon class="tap-image-tool-icon"><EditPen /></el-icon><span>高级编辑</span>
            </button>
            <button class="tap-image-tool-labeled" type="button" aria-label="元素替换" @click.stop="createElementReplacement(false, node)" data-review-write><el-icon class="tap-image-tool-icon"><MagicStick /></el-icon><span>元素替换</span></button>
            <button class="tap-image-tool-labeled" type="button" aria-label="视频去字幕" title="自动识别并去除字幕 · 40积分/秒" :disabled="node.status === 'uploading'" @click.stop="runVideoSubtitleRemoval(node)" data-review-write>
              <el-icon class="tap-image-tool-icon"><MagicStick /></el-icon><span>去字幕</span>
            </button>
            <button class="is-icon-only" type="button" aria-label="预览视频" data-tooltip="预览" @click.stop="openMediaPreview(node)"><el-icon><View /></el-icon></button>
            <button class="is-icon-only" type="button" aria-label="下载视频" data-tooltip="下载" @click.stop="downloadMedia(node)"><el-icon><Download /></el-icon></button>
          </div>

          <div
            v-if="node.type === 'image' && getNodeOutputUrl(node) && selectedNodeIds.length === 1 && selectedNodeId === node.id && editingNodeNameId !== node.id && node.status !== 'running'"
            class="tap-node-image-tools"
            :style="{
              ...getNodeToolbarStyle(node),
              '--image-feature-panel-max-height': `${getImageFeaturePanelMaxHeight(node)}px`,
              '--image-feature-panel-shift-x': `${getImageFeaturePanelShiftX(node)}px`,
              '--image-feature-ui-scale': String(getImageFeatureUiScale())
            }"
            @pointerdown.stop
            @mousedown.stop
            @click.stop
          >
            <button
              class="tap-image-tool-labeled"
              type="button"
              v-if="hasModel('wavespeed-image-upscaler')"
              aria-label="图片超分"
              :disabled="!!imageFeatureBusyNodeId || node.status === 'uploading'"
              @click.stop="runAiUpscaleImageNode(node)"
             data-review-write>
              <el-icon class="tap-image-tool-icon" aria-hidden="true"><MagicStick /></el-icon>
              <span>超分</span>
            </button>
            <button v-if="hasModel('gpt-image-2-image-edit')" class="tap-image-tool-labeled" type="button" aria-label="物品缩小白底图" :disabled="!!imageFeatureBusyNodeId || node.status === 'uploading'" @click.stop="runWhiteBackgroundImageNode(node)" data-review-write><el-icon class="tap-image-tool-icon"><Picture /></el-icon><span>缩小白底</span></button>
            <button class="tap-image-tool-labeled" type="button" aria-label="编辑图片" @click.stop="openImageEditor(node, 'move')" data-review-write><el-icon class="tap-image-tool-icon"><EditPen /></el-icon><span>编辑</span></button>
            <button
              class="tap-image-tool-labeled"
              type="button"
              aria-label="打开图片自由变换"
              aria-haspopup="dialog"
              title="在独立编辑区调整图片与背景"
              :disabled="reviewReadOnly || node.status === 'uploading'"
              @click.stop="openImageTransform(node)"
              data-review-write
            >
              <el-icon class="tap-image-tool-icon" aria-hidden="true"><FullScreen /></el-icon>
              <span>变换 / 背景</span>
            </button>
            <button
              class="tap-image-tool-labeled"
              :class="{ 'is-active': imageFeatureMenu.nodeId === node.id && imageFeatureMenu.type === 'multi-grid' }"
              type="button"
              aria-haspopup="dialog"
              aria-label="多宫格"
              @click.stop="toggleImageFeatureMenu(node, 'multi-grid')"
            >
              <el-icon class="tap-image-tool-icon" aria-hidden="true"><Box /></el-icon>
              <span>多宫格</span><b aria-hidden="true">⌄</b>
            </button>
            <button
              class="tap-image-tool-labeled"
              :class="{ 'is-active': imageGridCutMenuNodeId === node.id }"
              type="button"
              aria-haspopup="dialog"
              aria-label="宫格切分"
              @click.stop="toggleImageGridCutMenu(node)"
            >
              <span class="tap-image-tool-grid-icon" aria-hidden="true"><i></i><i></i><i></i><i></i></span>
              <span>宫格切分</span><b aria-hidden="true">⌄</b>
            </button>
            <button class="tap-image-tool-labeled" type="button" aria-label="生成全景图" @click.stop="toggleImageFeatureMenu(node, 'panorama')" data-review-write>
              <el-icon class="tap-image-tool-icon" aria-hidden="true"><FullScreen /></el-icon>
              <span>全景</span>
            </button>
            <button
              class="tap-image-tool-labeled"
              :class="{ 'is-active': imageFeatureMenu.nodeId === node.id && imageFeatureMenu.type === 'more' }"
              type="button"
              aria-haspopup="menu"
              aria-label="更多图片功能"
              @click.stop="toggleImageFeatureMenu(node, 'more')"
            >
              <el-icon class="tap-image-tool-icon" aria-hidden="true"><MoreFilled /></el-icon>
              <span>更多</span>
            </button>
            <button class="is-icon-only" type="button" aria-label="预览图片" data-tooltip="预览" @click.stop="openMediaPreview(node)">
              <el-icon aria-hidden="true"><View /></el-icon>
            </button>
            <button v-for="file in stickerDownloads(node)" :key="file.outputUrl" type="button" class="tap-image-tool-labeled"
              :disabled="mediaDownload.active" @click.stop="downloadMedia(file)"><el-icon><Download /></el-icon>
              <span>{{ file.outputs.metadata.sticker_role === 'cover' ? '下载 PNG' : '下载 GIF' }}</span>
            </button>
            <button v-if="!stickerDownloads(node).length" class="is-icon-only" type="button" aria-label="下载图片" data-tooltip="下载" @click.stop="downloadMedia(node)">
              <el-icon class="tap-image-tool-icon" aria-hidden="true"><Download /></el-icon>
            </button>
            <button
              v-if="getImageGenerationVersions(node).length > 1"
              class="tap-image-tool-labeled tap-image-download-all"
              type="button"
              aria-label="下载全部图片版本"
              :disabled="mediaDownload.active"
              @click.stop="downloadAllImageVersions(node)"
            >
              <el-icon class="tap-image-tool-icon" aria-hidden="true"><Folder /></el-icon>
              <span>全部下载</span>
            </button>

            <section v-if="imageFeatureMenu.nodeId === node.id && imageFeatureMenu.type === 'edit'" class="tap-image-feature-panel tap-image-edit-menu" role="menu" aria-label="图片编辑工具">
              <button type="button" role="menuitem" @click="openImageEditor(node, 'move')">编辑图片 · 旋转与裁剪</button>
              <button v-if="hasModel('wavespeed-qwen-image-edit')" type="button" role="menuitem" @click="openImageQuickEdit(node)">快捷编辑 · 描述修改</button>
              <button type="button" role="menuitem" @click="openImageInpaint(node, 'redraw')">局部重绘</button>
              <button type="button" role="menuitem" @click="openImageInpaint(node, 'erase')">擦除</button>
              <button type="button" role="menuitem" @click="openImageOutpaint(node)">扩图</button>
              <button type="button" role="menuitem" @click="openImageTransform(node)">自由变换 / 背景</button>
            </section>
            <section v-if="imageFeatureMenu.nodeId === node.id && imageFeatureMenu.type === 'layers'" class="tap-image-feature-panel tap-image-quick-edit-panel tap-layer-settings" role="dialog" aria-label="图层拆分设置">
              <header><span><b>图层拆分</b><small>分离主体与背景，生成可独立编辑的 PNG 图层</small></span><button type="button" aria-label="关闭图层拆分" @click="closeImageFeatureMenu">×</button></header>
              <textarea v-model="imageLayerPrompt" rows="3" maxlength="1000" placeholder="可选：描述希望分离的主体，例如人物、商品、背景" aria-label="图层拆分描述" :disabled="imageFeatureBusyNodeId === node.id"></textarea>
              <label>目标图层数<select v-model.number="imageLayerCount" aria-label="目标图层数" :disabled="imageFeatureBusyNodeId === node.id"><option v-for="count in [2,3,4,5,6,7,8]" :key="count" :value="count">{{ count }} 层</option></select></label>
              <p>保留原图。实际层数与分离效果取决于画面内容。</p>
              <button class="tap-image-feature-confirm" type="button" :disabled="!!imageFeatureBusyNodeId || node.status === 'uploading'" @click="runImageLayerSplit(node)">{{ imageFeatureBusyNodeId === node.id ? '正在拆分图层…' : '确认拆分' }}</button>
            </section>
            <section v-if="imageFeatureMenu.nodeId === node.id && imageFeatureMenu.type === 'panorama'" class="tap-image-feature-panel tap-image-quick-edit-panel tap-layer-settings" role="dialog" aria-label="生成全景图">
              <header><span><b>生成全景图</b><small>以当前图片为参考，生成 2:1 全景环境</small></span><button type="button" aria-label="关闭全景设置" @click="closeImageFeatureMenu">×</button></header>
              <label>清晰度<select v-model="panoramaResolution" aria-label="全景清晰度"><option value="1k">1K</option><option value="2k">2K</option></select></label>
              <label>质量<select v-model="panoramaQuality" aria-label="全景质量"><option value="low">标准</option><option value="medium">中等质量</option><option value="high">高质量</option></select></label>
              <p>生成前按模型与参数校验积分</p>
              <button class="tap-image-feature-confirm" type="button" :disabled="!!imageFeatureBusyNodeId || node.status === 'uploading'" @click="runImagePanorama(node)">生成全景图</button>
            </section>

            <section
              v-if="imageFeatureMenu.nodeId === node.id && imageFeatureMenu.type === 'quick-edit'"
              class="tap-image-feature-panel tap-image-quick-edit-panel"
              role="dialog"
              aria-label="快捷编辑"
              @pointerdown.stop
              @mousedown.stop
              @click.stop
            >
              <header>
                <span><b>快捷编辑</b><small>描述想要的结果，其余内容尽量保持原样</small></span>
                <button type="button" aria-label="关闭快捷编辑" @click="closeImageFeatureMenu">×</button>
              </header>
              <textarea
                v-model.trim="imageQuickEditPrompt"
                rows="4"
                maxlength="1600"
                placeholder="例如：把杯子改成磨砂黑色，保持构图、背景和光影不变…"
                aria-label="快捷编辑描述"
              ></textarea>
              <div class="tap-image-quick-edit-suggestions" aria-label="快捷编辑建议">
                <button
                  v-for="suggestion in imageQuickEditSuggestions"
                  :key="suggestion"
                  type="button"
                  @click="selectImageQuickEditSuggestion(suggestion)"
                >{{ suggestion }}</button>
              </div>
              <div class="tap-image-upscale-model">
                <span><b>{{ imagePrecisionEditModel }}</b><small>参考图编辑 · 快速低成本</small></span>
                <em>{{ imageQuickEditCost }} 积分</em>
              </div>
              <button
                class="tap-image-feature-confirm"
                type="button"
                :disabled="!imageQuickEditPrompt.trim() || imageFeatureBusyNodeId === node.id || node.status === 'uploading'"
                @click="runImageQuickEdit(node)"
               data-review-write>{{ imageFeatureBusyNodeId === node.id ? '编辑中…' : `快捷编辑 · ${imageQuickEditCost} 积分` }}</button>
            </section>

            <section
              v-if="imageFeatureMenu.nodeId === node.id && imageFeatureMenu.type === 'more'"
              class="tap-image-feature-panel tap-image-action-menu tap-image-more-menu"
              role="menu"
              aria-label="更多图片功能"
              @pointerdown.stop
              @mousedown.stop
              @click.stop
            >
              <header>
                <span><b>更多图片功能</b><small>常用图片工具</small></span>
                <button type="button" aria-label="关闭更多图片功能" @click="closeImageFeatureMenu">×</button>
              </header>
              <button v-if="hasModel('wavespeed-qwen-image-layered')" type="button" role="menuitem" :disabled="!!imageFeatureBusyNodeId || node.status === 'uploading'" @click="toggleImageFeatureMenu(node, 'layers')" data-review-write><span class="tap-image-more-icon"><el-icon><Document /></el-icon></span><b>图层拆分</b><em>›</em></button>
              <button type="button" role="menuitem" :disabled="node.status === 'uploading'" @click="openImageCollage(node)"><span class="tap-image-more-icon"><el-icon><Picture /></el-icon></span><b>拼图</b><em>›</em></button>
              <button v-if="hasModel('wavespeed-qwen-image-edit')" type="button" role="menuitem" @click="openImageQuickEdit(node)" data-review-write>
                <span class="tap-image-more-icon" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="m12 3 1.2 4.1L17 9l-3.8 1.9L12 15l-1.2-4.1L7 9l3.8-1.9L12 3Z"/><path d="m18.5 14 .7 2.3 2.3.7-2.3.7-.7 2.3-.7-2.3-2.3-.7 2.3-.7.7-2.3Z"/></svg></span><b>快捷编辑</b><em>›</em>
              </button>
              <button v-if="hasModel('wavespeed-background-remover')" type="button" role="menuitem" :disabled="!!imageFeatureBusyNodeId || node.status === 'uploading'" @click="runRemoveBackgroundImageNode(node)" data-review-write>
                <span class="tap-image-more-icon tap-image-cutout-icon" aria-hidden="true"><svg viewBox="0 0 24 24"><path class="cutout-frame" d="M4 8V5a1 1 0 0 1 1-1h3M16 4h3a1 1 0 0 1 1 1v3M20 16v3a1 1 0 0 1-1 1h-3M8 20H5a1 1 0 0 1-1-1v-3"/><circle cx="12" cy="9" r="2.6"/><path d="M7.5 18c.35-3.05 1.85-4.6 4.5-4.6s4.15 1.55 4.5 4.6"/></svg></span><b>AI 去背景</b><em>›</em>
              </button>
              <button type="button" role="menuitem" @click="runPreparedImageSkillFeature(node, 'product-mockup', '产品 Mockup', { autoRun: true })" data-review-write>
                <span class="tap-image-more-icon" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="m8 5 2.1-1.5h3.8L16 5l3.5 1.4-1.7 4-2.3-.8V21h-7V9.6l-2.3.8-1.7-4L8 5Z"/><path d="M9.8 3.7c.4 1.2 1.1 1.8 2.2 1.8s1.8-.6 2.2-1.8"/></svg></span><b>产品 Mockup</b><em>›</em>
              </button>
              <button type="button" role="menuitem" @click="openImageInpaint(node, 'redraw')" data-review-write>
                <span class="tap-image-more-icon" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M4 17.5V20h2.5L18.8 7.7l-2.5-2.5L4 17.5Z"/><path d="m14.8 6.7 2.5 2.5M5 13.5h4M4 9.5h7"/></svg></span><b>局部重绘</b><em>›</em>
              </button>
              <button type="button" role="menuitem" @click="openImageInpaint(node, 'erase')" data-review-write>
                <span class="tap-image-more-icon" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="m7.5 18.5-3-3a2 2 0 0 1 0-2.8l8.2-8.2a2 2 0 0 1 2.8 0l4 4a2 2 0 0 1 0 2.8l-7.2 7.2H7.5Z"/><path d="m10 7.2 6.8 6.8M7.5 18.5H20"/></svg></span><b>擦除</b><em>›</em>
              </button>
              <button type="button" role="menuitem" @click="openImageEditor(node, 'crop')" data-review-write>
                <span class="tap-image-more-icon" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M7 3v14h14M3 7h14v14"/></svg></span><b>裁剪</b><em>›</em>
              </button>
              <button type="button" role="menuitem" @click="openImageEditor(node, 'move')" data-review-write>
                <span class="tap-image-more-icon" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M4 12a8 8 0 0 1 13.7-5.6L20 8.7M20 4v4.7h-4.7M20 12a8 8 0 0 1-13.7 5.6L4 15.3M4 20v-4.7h4.7"/></svg></span><b>翻转与旋转</b><em>›</em>
              </button>
            </section>

            <section
              v-if="imageFeatureMenu.nodeId === node.id && imageFeatureMenu.type === 'multi-grid'"
              class="tap-image-feature-panel tap-image-multi-grid-panel"
              :class="{ 'is-compact': !imageMultiGridFeature }"
              role="dialog"
              aria-label="多宫格生成"
              @pointerdown.stop
              @mousedown.stop
              @click.stop
            >
              <nav class="tap-image-multi-grid-nav" aria-label="多宫格类型" role="menu">
                <button
                  v-for="feature in imageMultiGridFeatures"
                  :key="feature.id"
                  type="button"
                  :class="{ 'is-selected': imageMultiGridFeature === feature.id }"
                  :aria-pressed="imageMultiGridFeature === feature.id"
                  role="menuitem"
                  @click="selectImageMultiGridFeature(feature.id)"
                >
                  <span>{{ feature.label }}</span>
                  <b aria-hidden="true">›</b>
                </button>
              </nav>

              <div v-if="imageMultiGridFeature && imageMultiGridCurrentFeature" class="tap-image-multi-grid-config">
                <header class="tap-image-multi-grid-heading">
                  <h3>{{ imageMultiGridCurrentFeature.label }}</h3>
                  <p>{{ imageMultiGridCurrentFeature.description }}</p>
                </header>

                <div
                  class="tap-image-multi-grid-demo"
                  :class="`is-${imageMultiGridFeature}`"
                  :aria-label="`${imageMultiGridCurrentFeature.label}布局预览`"
                >
                  <img
                    v-for="index in imageMultiGridPreviewCellCount"
                    :key="index"
                    :src="getNodeCanvasThumbnailUrl(node)"
                    alt=""
                    :style="{ objectPosition: getImageMultiGridPreviewPosition(index) }"
                    draggable="false"
                  >
                </div>

                <template v-if="imageMultiGridFeature === 'character-three-view'">
                  <label class="tap-image-multi-grid-template">
                    <select v-model="imageMultiGridSettings.characterPromptTemplate" aria-label="角色三视图提示词模板">
                      <option value="">提示词模板</option>
                      <option v-for="template in imageMultiGridPromptTemplates['character-three-view']" :key="template.value" :value="template.value">{{ template.label }}</option>
                    </select>
                  </label>
                  <label>比例</label>
                  <div class="tap-image-multi-grid-choice-row">
                    <button
                      v-for="ratio in ['1:1', '4:3', '16:9']"
                      :key="ratio"
                      type="button"
                      :class="{ 'is-selected': imageMultiGridSettings.characterRatio === ratio }"
                      :aria-pressed="imageMultiGridSettings.characterRatio === ratio"
                      @click="setImageMultiGridSetting('characterRatio', ratio)"
                     data-review-write>{{ ratio }}</button>
                  </div>
                </template>

                <template v-else-if="imageMultiGridFeature === 'multi-camera-nine-grid'">
                  <label>模式</label>
                  <div class="tap-image-multi-grid-camera-modes">
                    <button
                      v-for="mode in [
                        { value: 'stable', label: '稳定', description: '保持人物一致性，但机位不丰富' },
                        { value: 'creative', label: '创意', description: '介于稳定与放飞之间' },
                        { value: 'free', label: '放飞', description: '机位丰富，但人物一致性不保证' },
                        { value: 'custom', label: '自定义', description: '自己输入提示词生成多机位' }
                      ]"
                      :key="mode.value"
                      type="button"
                      :class="{ 'is-selected': imageMultiGridSettings.multiCameraMode === mode.value }"
                      :aria-pressed="imageMultiGridSettings.multiCameraMode === mode.value"
                      @click="setImageMultiGridSetting('multiCameraMode', mode.value)"
                     data-review-write><strong>{{ mode.label }}</strong><small>{{ mode.description }}</small></button>
                  </div>
                  <textarea
                    v-if="imageMultiGridSettings.multiCameraMode === 'custom'"
                    v-model="imageMultiGridSettings.multiCameraCustomPrompt"
                    rows="3"
                    maxlength="1200"
                    placeholder="输入希望生成的机位、景别和镜头变化..."
                    aria-label="自定义多机位描述"
                  ></textarea>
                </template>

                <template v-else-if="imageMultiGridFeature === 'storyboard-nine-grid'">
                  <label class="tap-image-multi-grid-template">
                    <select v-model="imageMultiGridSettings.storyboardPromptTemplate" aria-label="九宫格分镜提示词模板">
                      <option value="">提示词模板</option>
                      <option v-for="template in imageMultiGridPromptTemplates['storyboard-nine-grid']" :key="template.value" :value="template.value">{{ template.label }}</option>
                    </select>
                  </label>
                  <textarea
                    v-model="imageMultiGridSettings.storyboardPrompt"
                    rows="5"
                    maxlength="1200"
                    placeholder="输入分镜剧情..."
                    aria-label="九宫格分镜剧情"
                  ></textarea>
                </template>

                <template v-else>
                  <label class="tap-image-multi-grid-template">
                    <select v-model="imageMultiGridSettings.superStoryboardPromptTemplate" aria-label="超级故事板提示词模板">
                      <option value="">提示词模板</option>
                      <option v-for="template in imageMultiGridPromptTemplates['super-storyboard']" :key="template.value" :value="template.value">{{ template.label }}</option>
                    </select>
                  </label>
                  <textarea
                    v-model="imageMultiGridSettings.superStoryboardPrompt"
                    rows="4"
                    maxlength="1600"
                    placeholder="输入故事板描述..."
                    aria-label="超级故事板描述"
                  ></textarea>
                  <label>清晰度</label>
                  <div class="tap-image-multi-grid-choice-row">
                    <button
                      v-for="resolution in ['1k', '2k', '4k']"
                      :key="resolution"
                      type="button"
                      :class="{ 'is-selected': imageMultiGridSettings.superStoryboardResolution === resolution }"
                      :aria-pressed="imageMultiGridSettings.superStoryboardResolution === resolution"
                      @click="setImageMultiGridSetting('superStoryboardResolution', resolution)"
                     data-review-write>{{ resolution.toUpperCase() }}</button>
                  </div>
                </template>

                <button
                  class="tap-image-multi-grid-generate"
                  type="button"
                  :disabled="!canRunImageMultiGrid || imageFeatureBusyNodeId === node.id || node.status === 'uploading'"
                  @click="runImageMultiGridFeature(node)"
                 data-review-write>
                  <span aria-hidden="true">ϟ</span>
                  <b>{{ imageMultiGridCost }}</b>
                  <strong>{{ imageFeatureBusyNodeId === node.id ? '生成中…' : '生成' }}</strong>
                </button>
              </div>
            </section>

            <section
              v-if="imageGridCutMenuNodeId === node.id"
              class="tap-image-grid-panel"
              role="dialog"
              aria-label="宫格切分"
              @pointerdown.stop
              @mousedown.stop
              @click.stop
            >
              <h3>预设宫格</h3>
              <div class="tap-image-grid-presets">
                <button
                  v-for="size in [2, 3, 4, 5]"
                  :key="size"
                  type="button"
                  :class="{ 'is-selected': imageGridCutSelection.rows === size && imageGridCutSelection.columns === size }"
                  @click="selectImageGridCutSize(size, size)"
                >{{ size }}×{{ size }}</button>
              </div>
              <h3>自定义</h3>
              <div class="tap-image-grid-custom" @mouseleave="clearImageGridCutPreview">
                <template v-for="row in imageGridCustomSizeOptions" :key="row">
                  <button
                    v-for="column in imageGridCustomSizeOptions"
                    :key="`${row}-${column}`"
                    type="button"
                    :aria-label="`${row} 行 ${column} 列`"
                    :class="{ 'is-active': isImageGridCutCellActive(row, column) }"
                    @mouseenter="previewImageGridCutSize(row, column)"
                    @focus="previewImageGridCutSize(row, column)"
                    @click="selectImageGridCutSize(row, column)"
                  ></button>
                </template>
              </div>
              <p>{{ imageGridCutSelection.rows }} 行 × {{ imageGridCutSelection.columns }} 列 · 共 {{ imageGridCutSelection.rows * imageGridCutSelection.columns }} 张</p>
              <button
                class="tap-image-grid-confirm"
                type="button"
                :disabled="imageGridCutBusyNodeId === node.id"
                @click="splitImageNodeToGrid(node)"
               data-review-write>
                {{ imageGridCutBusyNodeId === node.id ? '切分中…' : `${imageGridCutSelection.rows}×${imageGridCutSelection.columns} 切分` }}
              </button>
            </section>
          </div>

          <section
            v-if="(node.type === 'image' || node.type === 'video') && mediaVersionPickerNodeId === node.id"
            class="tap-image-version-picker-side"
            :style="{ '--image-version-ui-scale': String(getImageFeatureUiScale()) }"
            role="dialog"
            :aria-label="`选择${node.type === 'video' ? '视频' : '图片'}版本`"
            @pointerdown.stop
            @mousedown.stop
            @click.stop
          >
            <header>
              <b>选择{{ node.type === 'video' ? '视频' : '图片' }}</b>
              <button type="button" :aria-label="`收起${node.type === 'video' ? '视频' : '图片'}选择`" title="收起版本选择" @click="closeMediaVersionPicker">
                <el-icon aria-hidden="true"><View /></el-icon>
              </button>
            </header>
            <div class="tap-image-version-grid">
              <button
                v-for="(version, index) in getMediaGenerationVersions(node)"
                :key="version.id"
                type="button"
                :class="{ 'is-selected': isActiveMediaGenerationVersion(node, version) }"
                :aria-label="`使用${node.type === 'video' ? '视频' : '图片'}版本 ${index + 1}`"
                :aria-pressed="isActiveMediaGenerationVersion(node, version)"
                @click="selectMediaGenerationVersion(node, version.id)"
              >
                <video
                  v-if="node.type === 'video'"
                  :src="version.url"
                  :poster="getVideoVersionPoster(version) || undefined"
                  muted
                  playsinline
                  preload="metadata"
                  @loadedmetadata="primeVideoPreview"
                  @error="retryVideoPreview"
                ></video>
                <img v-else :src="version.outputs.metadata?.sticker_role === 'animation' ? version.url : getImageVersionThumbnailUrl(version.url)" :alt="`图片版本 ${index + 1}`" loading="lazy">
                <span v-if="version.outputs.metadata?.sticker_role" class="canvas-sticker-format">{{ version.outputs.metadata.sticker_role === 'cover' ? 'PNG 封面' : 'GIF 动图' }}</span>
              </button>
            </div>
          </section>

          <!-- Video Node Shell -->
          <ElementReplacementNode v-if="isElementReplacement(node)" :node="node" :nodes="nodes" :catalog="storyModels" :readonly="reviewReadOnly" :busy="replacementBusy(node)" :cost="replacementCost(node)" :upload="uploadReplacementMedia" @change="saveReplacementDraft(node, $event)" @generate="runElementReplacement(node)" @focus="focusStoryProductionNode" @drag="startNodeDrag($event, node.id)" />
          <div v-else-if="node.type === 'video'" class="tap-empty-shell tap-video-empty" :class="{ 'has-local-asset': !!getNodeOutputUrl(node) }" :style="getMediaNodeShellStyle(node)">
             <span v-if="!isVideoMergeResult(node)" class="tap-node-hd floating" aria-label="高清画质">HD</span>
             <video
               v-if="getNodeOutputUrl(node) && isNodeMediaNearViewport(node)"
               :key="getNodeOutputUrl(node)"
               :src="getNodeOutputUrl(node)"
               :poster="getNodeVideoPoster(node) || undefined"
               playsinline
               muted
               :preload="selectedNodeId === node.id ? 'metadata' : 'none'"
               data-local-asset
               draggable="false"
               @loadedmetadata="handleMediaMetadataLoaded(node, $event)"
               @error="handleMediaLoadError(node, $event)"
               @dragstart.prevent
             ></video>
             <el-icon v-else><VideoPlay /></el-icon>
             <button
               v-if="getVideoGenerationVersions(node).length > 1"
               class="tap-image-version-count"
               type="button"
               :aria-label="`查看 ${getVideoGenerationVersions(node).length} 个视频版本`"
               @pointerdown.stop
               @click.stop="toggleMediaVersionPicker(node)"
             >
               <el-icon aria-hidden="true"><VideoCamera /></el-icon>
               <span>{{ getVideoGenerationVersions(node).length }}</span>
             </button>
             <button
               v-if="getVideoGenerationVersions(node).length > 1 && selectedNodeIds.length === 1 && selectedNodeId === node.id && node.status !== 'running'"
               class="tap-image-version-replace"
               type="button"
               @pointerdown.stop
               @click.stop="toggleMediaVersionPicker(node)"
             >
               <span aria-hidden="true">↻</span>
               <b>替换</b>
             </button>
             <div v-if="getNodeOutputUrl(node)" class="tap-media-actions" @pointerdown.stop @click.stop>
                <button type="button" aria-label="放大查看" title="放大查看" @click.stop="openMediaPreview(node)">
                  <span class="tap-media-icon tap-media-icon-expand" aria-hidden="true"></span>
                </button>
                <button v-if="!reviewReadOnly" type="button" aria-label="裁切视频" title="裁切视频" :disabled="!canTrimMedia(node)" @click.stop="openMediaTrim(node)" data-review-write><el-icon><Scissor /></el-icon></button>
                <button type="button" aria-label="下载视频" title="下载视频" @click.stop="downloadMedia(node)">
                  <span class="tap-media-icon tap-media-icon-download" aria-hidden="true"></span>
                </button>
                <button v-if="getVideoGenerationVersions(node).length > 1" type="button" aria-label="下载全部视频版本" title="下载全部视频版本" :disabled="mediaDownload.active" @click.stop="downloadAllMediaVersions(node)">
                  <el-icon aria-hidden="true"><Folder /></el-icon>
                </button>
             </div>
             <div v-if="node.status === 'running'" class="tap-generation-overlay">
                <div v-if="!isTaskStatusUncertain(node)" class="tap-generation-orbit" aria-hidden="true"></div>
                <strong>{{ getNodeStatusText(node) }}</strong>
                <span>{{ getNodeGenerationStatusDetail(node) }}</span>
                <span v-if="generationStage(node) === 'reconciliation_required'">将定期检查结果</span>
                <button v-else-if="isTaskStatusUncertain(node)" class="tap-task-status-query" type="button" @pointerdown.stop @click.stop="resumePendingCanvasTasks()">查询任务状态</button>
                <i v-else aria-hidden="true"></i>
             </div>
             <div v-if="node.status === 'failed' && node.error" class="tap-image-generation-error" role="alert" :title="publicGenerationError(node.error)">
               <strong>视频处理失败</strong>
               <span>{{ publicGenerationError(node.error) }}</span>
             </div>
             <div v-else class="tap-video-ref-badge">
                 <strong>{{ getNodeStatusText(node) }}</strong>
             </div>
          </div>

          <CharacterSheetCard v-else-if="node.data?.characterSheet" :name="node.name" :url="getNodeOutputUrl(node)" :voice-url="node.data.characterSheet.voiceUrl" :status="node.status" :error="node.error" @preview="openMediaPreview(node)" />

          <!-- Image Node Shell -->
          <div v-else-if="node.type === 'image'" class="tap-empty-shell tap-image-empty tap-media-empty" :class="{ 'has-local-asset': !!getNodeOutputUrl(node) }" :style="getImageNodeShellStyle(node)">
             <img v-if="getNodeOutputUrl(node) && isNodeMediaNearViewport(node)" :key="getNodeCanvasThumbnailUrl(node)" v-canvas-image="imageQueue" :data-canvas-src="getNodeCanvasThumbnailUrl(node)" alt="" data-local-asset :data-canvas-thumbnail="getNodeCanvasThumbnailUrl(node) !== getNodeOutputUrl(node) ? '' : undefined" draggable="false" decoding="async" @load="handleMediaMetadataLoaded(node, $event)" @error="handleMediaLoadError(node, $event)" @dragstart.prevent>
             <button v-else-if="!reviewReadOnly && canRestoreGridCutTile(node)" class="tap-task-status-query" style="color: rgba(255, 255, 255, .92)" type="button" title="读取已保存原图并本地裁切，保留节点和连线，不调用模型、不消耗生成积分" @pointerdown.stop @click.stop="restoreGridCutTile(node)">从原图恢复</button>
             <el-icon v-else><Picture /></el-icon>
             <button
               v-if="getImageGenerationVersions(node).length > 1"
               class="tap-image-version-count"
               type="button"
               :aria-label="`查看 ${getImageGenerationVersions(node).length} 个图片版本`"
               @pointerdown.stop
               @click.stop="toggleImageVersionPicker(node)"
             >
               <el-icon aria-hidden="true"><Picture /></el-icon>
               <span>{{ getImageGenerationVersions(node).length }}</span>
             </button>
             <button
               v-if="getImageGenerationVersions(node).length > 1 && selectedNodeIds.length === 1 && selectedNodeId === node.id && node.status !== 'running'"
               class="tap-image-version-replace"
               type="button"
               @pointerdown.stop
               @click.stop="toggleImageVersionPicker(node)"
             >
               <span aria-hidden="true">↻</span>
               <b>替换</b>
             </button>
             <div v-if="node.status === 'running'" class="tap-generation-overlay">
                <div v-if="!isTaskStatusUncertain(node)" class="tap-generation-orbit" aria-hidden="true"></div>
                <strong>{{ getNodeStatusText(node) }}</strong>
                <span>{{ getNodeGenerationStatusDetail(node) }}</span>
                <span v-if="generationStage(node) === 'reconciliation_required'">将定期检查结果</span>
                <button v-else-if="isTaskStatusUncertain(node)" class="tap-task-status-query" type="button" @pointerdown.stop @click.stop="resumePendingCanvasTasks()">查询任务状态</button>
                <i v-else aria-hidden="true"></i>
             </div>
             <div v-if="node.status === 'failed'" class="tap-image-generation-error" role="alert" :title="publicGenerationError(node.error || '图片处理失败，请重试')">
               <strong>图片处理失败</strong>
               <span>{{ publicGenerationError(node.error || '请选中节点后重新生成') }}</span>
             </div>
             <div class="tap-video-ref-badge">
                 <strong>{{ getNodeStatusText(node) }}</strong>
             </div>
          </div>

          <!-- Music Node Shell -->
          <div v-else-if="node.type === 'music'" class="tap-empty-shell tap-music-empty" :class="{ 'has-audio-asset': !!getNodeOutputUrl(node) }">
             <template v-if="getNodeOutputUrl(node)">
               <div class="tap-audio-node-toolbar" @pointerdown.stop @click.stop>
                 <button type="button" @click="cycleAudioPlaybackRate(node)">{{ getAudioPlaybackRate(node) }}x</button>
                 <select v-if="getAudioTracks(node).length > 1" class="tap-audio-track-select" aria-label="选择歌曲" :value="getNodeOutputUrl(node)" @change="selectAudioTrack(node, $event)">
                   <option v-for="(track, index) in getAudioTracks(node)" :key="track.url" :value="track.url">歌曲 {{ index + 1 }} / {{ getAudioTracks(node).length }}</option>
                 </select>
                 <div
                   class="tap-audio-drag-handle"
                   role="button"
                   tabindex="0"
                   aria-label="拖动音频节点"
                   title="按住拖动音频节点"
                   @pointerdown.stop="startNodeDrag($event, node.id)"
                 ><i></i><i></i><i></i><i></i><i></i><i></i></div>
                 <button v-if="!reviewReadOnly" type="button" aria-label="裁切音频" title="裁切音频" :disabled="!canTrimMedia(node)" @click.stop="openMediaTrim(node)" data-review-write><el-icon><Scissor /></el-icon></button>
                 <button type="button" aria-label="下载音频" @click="downloadMedia(node)"><span class="tap-audio-download-icon" aria-hidden="true"></span></button>
               </div>
               <div class="tap-audio-waveform" :style="{ '--audio-progress': getAudioProgress(node) + '%' }" @pointerdown.stop @click.stop="seekAudioNode(node, $event)">
                 <span v-for="(height, index) in audioWaveformBars" :key="index" :style="{ height: height + '%' }"></span>
                 <i aria-hidden="true"></i>
               </div>
               <footer class="tap-audio-node-footer" @pointerdown.stop @click.stop>
                 <time>{{ formatAudioTime(getAudioNodeState(node).currentTime) }} / {{ formatAudioTime(getAudioNodeState(node).duration) }}</time>
                 <button type="button" :aria-label="getAudioNodeState(node).playing ? '暂停音频' : '播放音频'" @click="toggleAudioNode(node)">
                   <span v-if="getAudioNodeState(node).playing" aria-hidden="true">Ⅱ</span>
                   <span v-else aria-hidden="true">▷</span>
                 </button>
               </footer>
               <audio
                 v-if="isNodeMediaNearViewport(node)"
                 class="tap-audio-native"
                 :key="getNodeOutputUrl(node)"
                 :data-audio-node-id="node.id"
                 :src="getNodeOutputUrl(node)"
                 preload="metadata"
                 @loadedmetadata="syncAudioNodeState(node, $event)"
                 @timeupdate="syncAudioNodeState(node, $event)"
                 @play="syncAudioNodeState(node, $event)"
                 @pause="syncAudioNodeState(node, $event)"
                 @ended="syncAudioNodeState(node, $event)"
               ></audio>
             </template>
             <span v-else class="tap-music-note" aria-hidden="true">♫</span>
             <div class="tap-video-ref-badge">
                 <strong>{{ getNodeStatusText(node) }}</strong>
             </div>
          </div>

          <!-- Text Node Shell -->
          <Scene3DPreview :style="getMediaNodeShellStyle(node)" v-else-if="(node.type === 'scene3d' || (node.type === 'text' && node.config.output_mode === 'scene3d'))" :text="String(node.outputText ?? node.outputs.output ?? '')" :active="selectedNodeIds.length === 1 && selectedNodeId === node.id && editingNodeNameId !== node.id" :toolbar-style="getNodeToolbarStyle(node)" :ui-scale="getImageFeatureUiScale()" :busy="node.status === 'running'" :mode="node.config.scene3d_mode || 'make'" :duration="Number(node.config.scene3d_duration || 8)" :readonly="reviewReadOnly" :publish-video="(file: File, generationKey: string, mediaDuration: number) => publishScene3DVideo(node, file, generationKey, mediaDuration)" :repair="(error: string) => repairScene3D(node, error)" :auto-video="node.config.scene3d_auto_video === true && ['succeeded', 'success'].includes(String(node.status))" :generation-key="getScene3DGenerationKey(node)" :saved-video-key="getScene3DSavedVideoKey(node)" :error="publicGenerationError(node.error || '')" />
          <section v-else-if="node.config.output_mode === 'story_production'" class="canvas-story-module" @dblclick.stop="openStoryProduction(node)">
            <small>CANVAS · 剧本制片</small><h3>从剧本到镜头</h3>
            <p>{{ String(node.config.story_script || node.inputs.prompt || '添加剧本，自动生成分镜、定妆、三视图、机位和视频。').slice(0, 180) }}</p>
            <template v-if="storyProductionState(node)"><div class="canvas-story-module-status"><strong>{{ storyProductionState(node)?.status === 'succeeded' ? '制作完成' : storyProductionState(node)?.status === 'failed' ? '制作中断' : productionStages[(storyProductionState(node)?.stage || 0)] }}</strong><span>{{ storyProductionState(node)?.plan ? `${storyProductionState(node)?.completed} / ${storyProductionState(node)?.total}` : '解析中' }}</span></div><progress :value="storyProductionState(node)?.plan ? storyProductionState(node)?.completed : undefined" :max="storyProductionState(node)?.total"></progress><p class="canvas-story-module-message" aria-live="polite">{{ storyProductionState(node)?.message }}</p></template>
            <ol v-else><li>读剧本 / 分镜</li><li>定妆 / 三视图</li><li>机位白模 / 批量出图与视频</li></ol>
            <button type="button" :disabled="reviewReadOnly" @pointerdown.stop @mousedown.stop @click.stop="openStoryProduction(node)">{{ storyProductionState(node)?.status === 'succeeded' ? '查看生成节点' : storyProductionState(node) ? '查看制作进度 / 继续' : '配置并自动制片' }} <span>→</span></button>
          </section>
          <TextNodeDocument v-else :text="getNodeDisplayText(node)" :title="node.name" :selected="selectedNodeIds.length === 1 && selectedNodeId === node.id && editingNodeNameId !== node.id" :readonly="reviewReadOnly" :busy="node.status === 'running'" :error="publicGenerationError(node.error)" :font-size="Number(node.data?.textFontSize || 18)" :ui-scale="getImageFeatureUiScale()" :toolbar-style="getNodeToolbarStyle(node)" @save="saveTextDocument(node, $event)" @font="setTextFontSize(node, $event)" />

          <div class="tap-node-label">
              <el-icon v-if="node.type === 'text'"><MenuIcon /></el-icon>
              <el-icon v-else-if="node.type === 'scene3d'"><Box /></el-icon>
              <el-icon v-else-if="node.type === 'image'"><Picture /></el-icon>
              <el-icon v-else-if="node.type === 'video'"><VideoCamera /></el-icon>
              <span v-else class="tap-node-label-note" aria-hidden="true">♫</span>
              <input
                v-if="editingNodeNameId === node.id"
                v-model="editingNodeNameDraft"
                :data-node-name-input="node.id"
                maxlength="48"
                aria-label="节点名称"
                @pointerdown.stop
                @click.stop
                @keydown.enter.prevent="commitNodeNameEdit(node)"
                @keydown.esc.prevent="cancelNodeNameEdit"
              >
              <button v-if="editingNodeNameId === node.id" class="tap-node-name-confirm" type="button" aria-label="保存节点名称" @pointerdown.prevent.stop @click.stop="commitNodeNameEdit(node)" data-review-write>✓</button>
              <template v-else>
                <button class="tap-node-name-button" type="button" title="点击修改节点名称" @pointerdown.prevent.stop @click.stop="startNodeNameEdit(node)" data-review-write>{{ node.name }}</button>
                <span v-if="isVideoMergeResult(node)" class="canvas-composite-node-badge">合成结果</span>
                <button class="tap-node-name-edit" type="button" aria-label="修改节点名称" title="修改节点名称" @pointerdown.prevent.stop @click.stop="startNodeNameEdit(node)" data-review-write><el-icon><EditPen /></el-icon></button>
              </template>
          </div>

          <section
            v-if="selectedNodeId === node.id && isVideoMergeResult(node)"
            class="canvas-composite-detail"
            @mousedown.stop
            @pointerdown.stop
            @wheel.stop
            @click.stop
          >
            <header>
              <span class="canvas-composite-detail__icon">
              </span>
              <span>
                <strong>视频合成结果</strong>
                <small>这是视频处理结果，不使用 AI 生成模型</small>
              </span>
              <button type="button" aria-label="播放合成视频" title="播放" @click="openMediaPreview(node)"><el-icon><VideoPlay /></el-icon></button>
            </header>
            <div class="canvas-composite-detail__meta">
              <span><small>处理方式</small><strong>视频合并</strong></span>
              <span><small>片段</small><strong>{{ getVideoMergeSourceCount(node) }} 个</strong></span>
              <span><small>时长</small><strong>{{ formatVideoMergeDuration(node) }}</strong></span>
              <span><small>画面</small><strong>{{ getVideoMergeResolutionLabel(node) }}</strong></span>
            </div>
            <section class="canvas-composite-detail__sources">
              <h4>片段顺序</h4>
              <ol>
                <li v-for="(source, index) in getVideoMergeSourceItems(node)" :key="source.nodeId">
                  <b>{{ index + 1 }}</b>
                  <video v-if="source.url" :src="source.url" muted playsinline preload="metadata"></video>
                  <span>
                    <strong>{{ source.name }}</strong>
                    <small>{{ source.available ? '已连接来源节点' : '来源节点已不可用' }}</small>
                  </span>
                </li>
              </ol>
            </section>
            <footer>
              <span>可以继续连接到其他视频处理或生成节点</span>
              <button type="button" @click="downloadMedia(node)">下载</button>
              <button class="is-primary" type="button" @click="editVideoMergeResult(node)" data-review-write>编辑合并</button>
            </footer>
          </section>

          <form
            v-else-if="
              selectedNodeId === node.id
              && selectedNodeIds.length === 1
              && !node.data?.characterSheet
              && shouldRenderPromptCard(node)
              && node.config.output_mode !== 'story_production'
              && !isElementReplacement(node)
              && !(node.type === 'music' && getNodeOutputUrl(node))
              && !(node.type === 'image' && imageFeatureMenu.nodeId === node.id && imageFeatureMenu.type)
              && !((node.type === 'image' || node.type === 'video') && mediaVersionPickerNodeId === node.id)
            "
            class="tap-prompt-card creator-home__promptCard input-container"
            :class="[
              'tap-mode-' + node.type,
              {
                'has-param-panel': promptParamPanelNodeId === node.id,
                'has-virtual-human-panel': (
                  promptParamPanelNodeId === node.id
                  && node.type === 'video'
                  && isArkSeedanceModel(node)
                  && getArkPortraitMode(node) !== 'none'
                ),
                'is-expanded': isPromptExpanded(node)
              }
            ]"
            @submit.prevent="quickGenerate(node.id)"
            @mousedown.stop
            @pointerdown.stop
            @wheel.stop
            @click.stop="closePromptMenus"
          >
              <button
                  class="canvas-prompt-expand"
                  :class="{ 'is-expanded': isPromptExpanded(node) }"
                  type="button"
                  :aria-expanded="isPromptExpanded(node)"
                  :aria-label="isPromptExpanded(node) ? '收起输入框' : '展开输入框'"
                  :title="isPromptExpanded(node) ? '收起输入框' : '展开输入框'"
                  @click.stop="togglePromptExpanded(node.id)"
              >
                  <el-icon><FullScreen /></el-icon>
              </button>
              <nav
                  v-if="node.type === 'video'"
                  class="canvas-video-mode-bar"
                  aria-label="视频生成模式"
                  @pointerdown.stop
                  @mousedown.stop
                  @click.stop
              >
                  <button
                      v-for="item in getVideoGenerationModeOptions(node)"
                      :key="item.value"
                      type="button"
                      :class="{ 'is-active': getVideoEffectiveMode(node) === item.value }"
                      :aria-pressed="getVideoEffectiveMode(node) === item.value"
                      :title="item.hint"
                      :disabled="reviewReadOnly || item.disabled"
                      @click.stop="selectVideoGenerationMode(node, item.value)"
                      data-review-write
                  >{{ item.label }}</button>
              </nav>
              <div v-if="node.type === 'video'" class="canvas-video-material-toolbar" @click.stop>
                  <span>可添加图片、视频或音频作为参考素材</span>
                  <button
                      type="button"
                      :disabled="reviewReadOnly"
                      @click.stop="openReferencePicker(node)"
                      data-review-write
                  >
                      <el-icon><Upload /></el-icon>
                      <span>上传</span>
                  </button>
              </div>
              <div v-if="node.type === 'image' || node.type === 'video' || node.type === 'text' || node.type === 'scene3d'" class="canvas-video-ref-strip" @click.stop>
                  <button
                      class="canvas-reference-add"
                      :class="{ 'is-active': referencePicker.visible && referencePicker.targetNodeId === node.id }"
                      type="button"
                      aria-label="添加参考素材"
                      title="添加参考素材"
                      @click.stop="openReferencePicker(node)"
                   data-review-write><el-icon><Picture /></el-icon></button>
                  <div
                      v-for="(ref, refIndex) in getCanvasPromptReferenceItems(node)"
                      :key="ref.nodeId + ref.url"
                      class="canvas-video-ref-item"
                  >
                    <el-tooltip
                        :disabled="ref.kind !== 'image' || !(ref.previewUrl || getReferencePreviewUrl(ref.url))"
                        placement="top"
                        :show-after="150"
                        :hide-after="0"
                        :show-arrow="false"
                        :enterable="false"
                        :persistent="false"
                        :offset="12"
                        popper-class="canvas-reference-hover-preview"
                    >
                      <template #content>
                        <img
                            :src="ref.previewUrl || getReferencePreviewUrl(ref.url)"
                            :alt="`参考图预览：${ref.label}`"
                            @error="handlePortraitPreviewError"
                        >
                      </template>
                      <button
                          class="canvas-video-ref-thumb"
                          type="button"
                          :class="['is-' + ref.role, 'is-' + ref.kind]"
                          :aria-label="`插入 @ 引用：${ref.label}`"
                          :title="ref.kind === 'image' ? undefined : `点击插入 @ 引用：${ref.label}`"
                          @pointerdown.prevent.stop="insertReferenceThumbnailMention(node, ref)"
                      >
                        <el-icon v-if="ref.kind === 'audio'" class="canvas-audio-ref-icon"><Mic /></el-icon>
                        <img v-else-if="ref.previewUrl" :src="ref.previewUrl" alt="" @error="handlePortraitPreviewError">
                        <video
                            v-else-if="ref.kind === 'video'"
                            :src="ref.url"
                            muted
                            playsinline
                            preload="metadata"
                            @loadedmetadata="primeVideoPreview"
                            @error="retryVideoPreview"
                        ></video>
                        <img v-else-if="getReferencePreviewUrl(ref.url)" :src="getReferencePreviewUrl(ref.url)" alt="" @error="handlePortraitPreviewError">
                        <strong v-else class="canvas-asset-ref-mark">方舟</strong>
                        <b v-if="node.type === 'text' || node.type === 'scene3d' || node.type === 'image'" class="canvas-ref-number">{{ refIndex + 1 }}</b>
                        <span>{{ node.type === 'text' || node.type === 'scene3d' || node.type === 'image' ? '↗' : ref.label }}</span>
                      </button>
                    </el-tooltip>
                    <button class="canvas-reference-remove" type="button" :aria-label="`删除引用：${ref.label}`" title="删除引用" @click.stop="removeCanvasPromptReference(node, ref)"><el-icon><Close /></el-icon></button>
                  </div>
                  <button
                      v-if="node.type === 'video' && canSwapVideoReferenceFrames(node)"
                      class="canvas-video-ref-swap"
                      type="button"
                      aria-label="互换首尾帧"
                      @click.stop="swapVideoReferenceFrames(node)"
                   data-review-write>
                      ⇄
                  </button>
                  <strong v-else-if="node.type === 'video' && getCanvasPromptReferenceItems(node).length" class="canvas-video-ref-mode">{{ getCanvasPromptReferenceSummary(node) }}</strong>
              </div>
              <div v-if="node.type === 'music'" class="canvas-music-cuebar">
                  <button type="button" @click.stop="appendMusicPromptCue(node, '[停顿0.5秒]')" data-review-write>停顿 <el-icon><ArrowDown /></el-icon></button>
                  <button type="button" @click.stop="appendMusicPromptCue(node, '[自然语气]')" data-review-write>语气词 <el-icon><ArrowDown /></el-icon></button>
              </div>
              <div class="canvas-prompt-editor">
                  <div
                      :key="node.id"
                      id="tapflow-prompt"
                      ref="promptEditorRef"
                      class="canvas-prompt-rich-editor"
                      :data-prompt-node-id="node.id"
                      contenteditable="true"
                      spellcheck="false"
                      role="textbox"
                      aria-label="生成提示词"
                      aria-multiline="true"
                      :data-placeholder="getActiveNodePlaceholder()"
                      :data-has-user-text="getPromptHasUserText(node) ? 'true' : 'false'"
                      @error.capture="handlePortraitPreviewError"
                      @focus="handlePromptEditorFocus"
                      @input="handlePromptInput"
                      @click="handlePromptEditorClick"
                      @keyup="handlePromptSelectionChange"
                      @keydown="handlePromptKeydown"
                  ></div>
                  <div v-if="promptMentionMenu.visible" class="canvas-mention-menu" @mousedown.stop @click.stop>
                      <label class="canvas-mention-search">
                          <el-icon><Search /></el-icon>
                          <input v-model.trim="promptMentionMenu.query" type="search" placeholder="搜索">
                      </label>

                      <template v-if="!promptMentionMenu.section">
                      <section v-if="filteredPromptMentionCandidates.length" class="canvas-mention-section">
                          <h4>画布素材</h4>
                          <button
                              v-for="(item, index) in filteredPromptMentionCandidates"
                              :key="item.id"
                              type="button"
                              :class="{ 'is-active': promptMentionMenu.activeIndex === index }"
                              @mouseenter="promptMentionMenu.activeIndex = index"
                              @click.stop="insertPromptMention(item)"
                           data-review-write>
                              <img v-if="item.kind === 'image' && item.previewUrl" :src="item.previewUrl" alt="" @error="handlePortraitPreviewError">
                              <span v-else class="canvas-mention-kind" :class="'is-' + item.kind">
                                  <el-icon><Mic v-if="item.kind === 'audio'" /><VideoPlay v-else-if="item.kind === 'video'" /><Picture v-else /></el-icon>
                              </span>
                              <b>{{ item.label }}<small v-if="item.nodeId === node.id" class="canvas-mention-current">当前图片</small></b>
                              <el-icon class="canvas-mention-trailing" :title="item.kind === 'audio' ? '参考音色' : mentionKindText(item.kind)">
                                  <Mic v-if="item.kind === 'audio'" /><VideoPlay v-else-if="item.kind === 'video'" /><Picture v-else />
                              </el-icon>
                          </button>
                      </section>

                      <section v-if="filteredPersonalMentionFolders.length" class="canvas-mention-section">
                          <h4>个人素材库</h4>
                          <button v-for="folder in filteredPersonalMentionFolders" :key="'personal-' + folder" type="button" @click.stop="openMentionAssetLibrary(folder)">
                              <span class="canvas-mention-folder">▰</span>
                              <b>{{ folder }}</b>
                              <span class="canvas-mention-chevron">›</span>
                          </button>
                          <p v-if="!promptMentionMenu.query">•••&nbsp;&nbsp;还有 5 个结果</p>
                      </section>

                      <section v-if="filteredTeamMentionFolders.length" class="canvas-mention-section">
                          <h4>团队素材库</h4>
                          <button v-for="folder in filteredTeamMentionFolders" :key="'team-' + folder" type="button" @click.stop="openMentionAssetLibrary(folder)">
                              <span class="canvas-mention-folder">▰</span>
                              <b>{{ folder }}</b>
                              <span class="canvas-mention-chevron">›</span>
                          </button>
                      </section>

                      <section v-if="selectedNode?.type === 'video' && filteredPromptMentionCommands.length" class="canvas-mention-section canvas-mention-commands">
                          <h4>指令</h4>
                          <button v-for="command in filteredPromptMentionCommands" :key="command" type="button" @click.stop="openPromptCommand(command)">
                              <span class="canvas-mention-command-icon">◎</span>
                              <b>{{ command }}</b>
                              <span v-if="command !== '时间'" class="canvas-mention-chevron">›</span>
                          </button>
                      </section>

                      <div class="canvas-mention-upload-actions">
                          <button type="button" @click.stop="uploadMentionAsset('image')" data-review-write><el-icon><Upload /></el-icon><b>上传本地参考图</b></button>
                          <button v-if="selectedNode?.type === 'video'" type="button" @click.stop="uploadMentionAsset('audio')" data-review-write><el-icon><Mic /></el-icon><b>上传参考音频</b></button>
                      </div>
                      </template>

                      <section v-else class="canvas-mention-section canvas-mention-command-options">
                          <button class="canvas-mention-command-back" type="button" @click.stop="backPromptCommandMenu">
                              <span>‹</span><b>{{ promptMentionMenu.section }}</b>
                          </button>
                          <button
                              v-for="option in filteredPromptCommandOptions"
                              :key="option"
                              type="button"
                              @click.stop="insertPromptCommandOption(promptMentionMenu.section, option)"
                           data-review-write>
                              <b>{{ option }}</b>
                          </button>
                      </section>
                  </div>
              </div>
              <section
                  v-if="promptSkillMenuNodeId === node.id && node.type === 'image'"
                  class="canvas-skill-menu"
                  aria-label="选择内置 Skill"
                  @pointerdown.stop
                  @mousedown.stop
                  @click.stop
              >
                  <div v-for="(column, columnIndex) in canvasSkillColumns" :key="columnIndex" class="canvas-skill-column">
                      <section v-for="group in column" :key="group.title" class="canvas-skill-group">
                          <h3>{{ group.title }}</h3>
                          <button
                              v-for="skill in group.skills"
                              :key="skill.id"
                              :class="{ 'is-selected': isPromptSkillSelected(node, skill.id) }"
                              type="button"
                              @click.stop="selectPromptSkill(node, skill.id)"
                           data-review-write>
                              <span class="canvas-skill-icon">{{ skill.icon }}</span>
                              <span class="canvas-skill-copy">
                                  <strong>{{ skill.label }}</strong>
                                  <small>{{ skill.description }}</small>
                              </span>
                              <span v-if="isPromptSkillSelected(node, skill.id)" class="canvas-skill-check">✓</span>
                          </button>
                      </section>
                  </div>
              </section>
              <section
                  v-else-if="promptSkillMenuNodeId === node.id && node.type === 'video'"
                  class="canvas-skill-menu is-video"
                  aria-label="选择视频 Skill"
                  @pointerdown.stop
                  @mousedown.stop
                  @click.stop
              >
                  <div class="canvas-skill-column">
                      <section class="canvas-skill-group">
                          <h3>视频生成</h3>
                          <button
                              v-for="skill in canvasVideoSkills"
                              :key="skill.id"
                              :class="{ 'is-selected': isPromptSkillSelected(node, skill.id) }"
                              type="button"
                              @click.stop="selectPromptSkill(node, skill.id)"
                              data-review-write>
                              <span class="canvas-skill-icon">{{ skill.icon }}</span>
                              <span class="canvas-skill-copy">
                                  <strong>{{ skill.label }}</strong>
                                  <small>{{ skill.description }}</small>
                              </span>
                              <span v-if="isPromptSkillSelected(node, skill.id)" class="canvas-skill-check">✓</span>
                          </button>
                      </section>
                      <section class="canvas-skill-group">
                          <h3>视频处理</h3>
                          <button
                              type="button"
                              :disabled="!isVideoMergeCandidate(node)"
                              @click.stop="startVideoMergeSkill(node)"
                           data-review-write>
                              <span class="canvas-skill-icon"><el-icon><Film /></el-icon></span>
                              <span class="canvas-skill-copy">
                                  <strong>合并视频</strong>
                                  <small>{{ isVideoMergeCandidate(node) ? '选择多个视频节点，调整顺序后合并' : '请等待当前视频上传或生成完成' }}</small>
                              </span>
                          </button>
                      </section>
                  </div>
              </section>
              <section
                  v-if="getPromptSkillSettingsDefinition(node)"
                  class="canvas-skill-settings-menu"
                  aria-label="调整 Skill 参数"
                  @pointerdown.stop
                  @mousedown.stop
                  @click.stop
              >
                  <header class="canvas-skill-settings-header">
                      <span class="canvas-skill-icon">{{ getPromptSkillSettingsDefinition(node)?.icon }}</span>
                      <span>
                          <strong>{{ getPromptSkillSettingsDefinition(node)?.label }}</strong>
                          <small>{{ getPromptSkillSettingsDefinition(node)?.description }}</small>
                      </span>
                      <button type="button" aria-label="关闭 Skill 参数" @click.stop="closePromptSkillSettings">×</button>
                  </header>
                  <section
                      v-for="parameter in getPromptSkillSettingsDefinition(node)?.parameters || []"
                      :key="parameter.id"
                      class="canvas-skill-parameter"
                  >
                      <h3>{{ parameter.label }}</h3>
                      <div>
                          <button
                              v-for="option in parameter.options"
                              :key="option.value"
                              :class="{ 'is-selected': getSkillParameterValue(node, promptSkillSettings.skillId, parameter) === option.value }"
                              type="button"
                              @click.stop="setPromptSkillParameter(node, promptSkillSettings.skillId, parameter.id, option.value)"
                           data-review-write>{{ option.label }}</button>
                      </div>
                  </section>
              </section>
              <div
                  v-if="promptPolishingNodeId === node.id"
                  class="canvas-prompt-polish-status"
                  role="status"
                  aria-live="polite"
                  aria-atomic="true"
              >
                  <el-icon class="is-loading"><Loading /></el-icon>
                  <span>
                      <strong>{{ promptPolishStage.title }}</strong>
                      <small>{{ promptPolishStage.detail }}</small>
                  </span>
              </div>
               <label v-if="node.type === 'image' && getImageOutputFormats(node).includes('gif')" class="canvas-sticker-option" @click.stop @pointerdown.stop>
                 <input type="checkbox" :checked="node.config.output_format === 'gif'" :disabled="reviewReadOnly"
                   @change="updateNodeConfig(node, 'output_format', node.config.output_format === 'gif' ? 'png' : 'gif')" data-review-write>
                 <strong>生成 GIF 动图</strong><small>按当前模型和参数报价</small>
               </label>
               <button v-if="catalogFieldIssue(nodeCatalogFields(node))" class="canvas-required-field" type="button"
                 @click.stop="promptParamPanelNodeId = node.id">{{ catalogFieldIssue(nodeCatalogFields(node)) }} · 打开参数设置</button>
               <footer class="creator-home__promptToolbar">
                  <div class="creator-home__leftTools">
                      <div v-if="node.type === 'scene3d'" class="canvas-scene3d-mode" role="group" aria-label="3D 创作模式">
                        <button type="button" :class="{ active: node.config.scene3d_mode !== 'modeling' }" :aria-pressed="node.config.scene3d_mode !== 'modeling'" :disabled="reviewReadOnly || node.status === 'running'" @click="setScene3DMode(node, 'make')"><el-icon><Box /></el-icon>3D Make</button>
                        <button type="button" :class="{ active: node.config.scene3d_mode === 'modeling' }" :aria-pressed="node.config.scene3d_mode === 'modeling'" :disabled="reviewReadOnly || node.status === 'running'" @click="setScene3DMode(node, 'modeling')"><el-icon><SetUp /></el-icon>3D Modeling</button>
                      </div>
                      <div v-if="node.type === 'text'" class="canvas-text-action-picker" @click.stop>
                        <button class="creator-home__select" type="button" :aria-expanded="textActionMenuNodeId === node.id" aria-label="文本生成快捷操作" @click="textActionMenuNodeId = textActionMenuNodeId === node.id ? '' : node.id"><span class="canvas-text-mode-icon">T</span><span>{{ node.config.output_mode === 'scene3d' ? '生成 3D' : '文本生成' }}</span><el-icon><ArrowDown /></el-icon></button>
                        <div v-if="textActionMenuNodeId === node.id" class="canvas-text-action-menu" role="menu"><button type="button" role="menuitem" :disabled="node.status === 'running'" @click="openStoryProduction(node)">剧本制片 · 自动链路</button><button v-if="hasModel('kimi-k3.1-pro')" type="button" role="menuitem" :disabled="node.status === 'running'" @click="setTextOutputMode(node, 'scene3d')">生成 3D</button><button v-if="node.config.output_mode === 'scene3d'" type="button" role="menuitem" :disabled="node.status === 'running'" @click="setTextOutputMode(node, 'text')">切换为文本生成</button><button v-for="action in textWritingActions" :key="action.label" type="button" role="menuitem" @click="applyTextWritingAction(action.prompt)">{{ action.label }}</button></div>
                      </div>
                      <span v-if="isAiUpscaleNode(node)" class="creator-home__select">{{ getNodeSelectedModelDisplayName(node) }} · {{ node.data?.targetResolution || '4K / 8K' }}</span>
                      <div v-else class="creator-home__modelPicker canvas-prompt-model" @pointerdown.stop @mousedown.stop @click.stop>
                          <button
                              class="creator-home__select"
                              :class="{ 'has-disabled-model': isNodeSelectedModelDisabled(node) }"
                              type="button"
                              :title="isNodeSelectedModelDisabled(node) ? getNodeModelDisabledReason(node, String(node.config.model || '')) : '选择模型'"
                              :aria-expanded="promptModelMenuNodeId === node.id"
                              @click.stop="togglePromptModelMenu(node.id)"
                          >
                              <span>{{ getNodeSelectedModelDisplayName(node) }}</span>
                              <el-icon v-if="isNodeSelectedModelDisabled(node)" class="canvas-model-current-lock"><Lock /></el-icon>
                              <el-icon><ArrowDown /></el-icon>
                          </button>
                          <div v-if="promptModelMenuNodeId === node.id" class="creator-home__modelMenu" @pointerdown.stop @mousedown.stop @click.stop @keydown.stop="onModelMenuKeydown">
                              <input v-model="modelSearchQuery" class="canvas-model-search" type="search" placeholder="搜索模型名称或分辨率" aria-label="搜索模型" @vue:mounted="focusModelSearch">
                              <p v-if="modelCatalogLoading" class="canvas-model-status" role="status">正在同步可用模型…</p>
                              <p v-else-if="!promptModelOptions.length && !modelCatalogError" class="canvas-model-status" role="status">{{ modelSearchQuery ? '没有匹配的模型，请尝试其他关键词' : '没有适合当前素材的模型' }}</p>
                              <div v-if="modelCatalogError" class="canvas-model-catalog-warning" role="status">
                                  <span>模型目录暂时未同步，请重新同步后选择可用模型。</span>
                                  <button type="button" :disabled="modelCatalogLoading" @click.stop="refreshModelCatalog">
                                      {{ modelCatalogLoading ? '同步中…' : '重新同步' }}
                                  </button>
                              </div>
                              <button
                                  v-for="{ value: model, label, badges, reason } in visiblePromptModelOptions"
                                  data-model-option
                                  :aria-pressed="isNodeModelSelected(node, model)"
                                  :key="model"
                                  :class="{ 'is-selected': isNodeModelSelected(node, model), 'is-disabled': !!reason }"
                                  type="button"
                                  :disabled="!!reason"
                                  :title="reason || getNodeModelOptionNotes(node, model).join('；')"
                                  @click.prevent.stop="selectPromptModel(node.id, model)"
                               data-review-write>
                                  <span class="canvas-model-option-copy">
                                      <strong class="canvas-model-option-name">{{ label }}</strong>
                                      <span v-if="reason" class="canvas-model-route-reason">{{ reason }}</span>
                                      <span v-if="badges.length" class="canvas-model-option-meta">
                                          <small
                                              v-for="badge in badges"
                                              :key="badge"
                                              class="canvas-model-capability-badge"
                                              :data-kind="getModelOptionBadgeKind(badge)"
                                          >{{ badge }}</small>
                                      </span>
                                      <span v-if="getNodeModelOptionNotes(node, model).length" class="canvas-model-option-notes">
                                          <em
                                              v-for="note in getNodeModelOptionNotes(node, model)"
                                              :key="note"
                                              class="canvas-model-option-note"
                                              :class="{ 'is-blocking': note === getNodeModelBlockingNotice(node) }"
                                          ><i aria-hidden="true">!</i>{{ note }}</em>
                                      </span>
                                  </span>
                                  <span v-if="reason" class="canvas-model-option-lock">
                                      <el-icon aria-hidden="true"><Lock /></el-icon>
                                      <small>{{ modelCatalogLoading ? '同步中' : '已禁用' }}</small>
                                  </span>
                                  <span v-else-if="isNodeModelSelected(node, model)" class="canvas-model-option-check" aria-hidden="true">✓</span>
                              </button>
                              <button v-if="promptModelOptions.length > modelListLimit" type="button" @click.stop="modelListLimit += 20">显示更多模型（剩余 {{ promptModelOptions.length - modelListLimit }}）</button>
                          </div>
                      </div>
                      <div v-if="!isAiUpscaleNode(node)" class="canvas-prompt-settings-anchor">
                          <button
                              class="creator-home__select canvas-prompt-settings"
                              :class="{ 'is-open': promptParamPanelNodeId === node.id }"
                              type="button"
                              aria-label="参数设置"
                              :aria-expanded="promptParamPanelNodeId === node.id"
                              @click.stop="togglePromptParamPanel(node.id)"
                          >
                              <el-icon><Operation /></el-icon>
                              <span>{{ node.type === 'text' || node.type === 'scene3d' ? '参数设置' : promptFooterText }}</span>
                              <el-icon><ArrowDown /></el-icon>
                          </button>
                          <section
                              v-if="promptParamPanelNodeId === node.id && node.type === 'image'"
                              class="creator-home__paramPanel canvas-prompt-paramPanel canvas-image-params"
                              role="dialog" aria-label="图片参数" @click.stop
                          >
                              <button class="canvas-image-params-close" type="button" aria-label="关闭图片参数" @click="togglePromptParamPanel(node.id)">×</button>
                              <section v-if="getNodeRatioOptions(node).length">
                                  <h3>比例</h3>
                                  <div class="canvas-image-ratios" :style="{ gridTemplateColumns: `repeat(${getNodeRatioOptions(node).length > 8 ? Math.ceil(getNodeRatioOptions(node).length / 2) : getNodeRatioOptions(node).length}, minmax(0, 1fr))` }" role="group" aria-label="图片比例">
                                      <button v-for="ratio in getNodeRatioOptions(node)" :key="ratio" type="button" :aria-label="`比例 ${ratio}`" :aria-pressed="node.config.ratio === ratio" :disabled="reviewReadOnly" @click="updateNodeConfig(node, 'ratio', ratio)" data-review-write><span class="canvas-ratio-shape"><i :style="imageRatioPreviewStyle(ratio)"></i></span><span>{{ ratio === 'adaptive' ? '自动' : ratio }}</span></button>
                                  </div>
                              </section>
                              <section v-if="getImageOutputFormats(node).length">
                                  <h3>输出格式</h3>
                                  <div class="canvas-image-resolutions" role="group" aria-label="输出格式">
                                      <button v-for="format in getImageOutputFormats(node).filter(value => value !== 'gif')" :key="format" type="button"
                                          :aria-pressed="(node.config.output_format === 'gif' ? 'png' : node.config.output_format || 'png') === format" :disabled="reviewReadOnly || node.config.output_format === 'gif'"
                                          @click="updateNodeConfig(node, 'output_format', format)" data-review-write>
                                          {{ format.toUpperCase() }}
                                      </button>
                                  </div>
                                  <small v-if="node.config.output_format === 'gif'">当前输出格式为 GIF。</small>
                              </section>
                              <section v-if="getNodeQualityOptions(node).length">
                                  <h3>生成质量</h3>
                                  <div class="canvas-image-resolutions">
                                      <button v-for="quality in getNodeQualityOptions(node)" :key="quality" type="button" :aria-label="`生成质量 ${quality}`" :aria-pressed="(node.config.quality || 'medium') === quality" :disabled="reviewReadOnly" @click="updateNodeConfig(node, 'quality', quality)" data-review-write>{{ quality === 'low' ? '低 · Low' : quality === 'medium' ? '中 · Medium' : quality === 'high' ? '高 · High' : quality }}</button>
                                  </div>
                              </section>
                              <section v-if="getNodeResolutionOptions(node).length">
                                  <h3>清晰度</h3>
                                  <div class="canvas-image-resolutions" role="group" aria-label="图片清晰度">
                                      <button v-for="resolution in getNodeResolutionOptions(node)" :key="resolution" type="button" :aria-label="`清晰度 ${resolution.toUpperCase()}`" :aria-pressed="String(node.config.resolution).toLowerCase() === resolution.toLowerCase()" :disabled="reviewReadOnly" @click="updateNodeConfig(node, 'resolution', resolution)" data-review-write>{{ resolution.toUpperCase() }}</button>
                                  </div>
                              </section>
                              <CatalogFields :fields="nodeCatalogFields(node)" :params="node.config.params"
                    :disabled="reviewReadOnly || node.status === 'running'" @change="node.config.params = $event" />
                  <label class="canvas-image-mode"><span>模式</span><select :value="node.config.imageEditMode" :disabled="reviewReadOnly" aria-label="图片生成模式" @change="updateNodeConfigFromEvent(node, 'imageEditMode', $event)" data-review-write><option v-for="item in imageModes" :key="item.value" :value="item.value">{{ item.label }}</option></select></label>
                          </section>
                      </div>
                      <button
                          v-if="(node.type === 'image' || node.type === 'video') && !isAiUpscaleNode(node)"
                          class="creator-home__skillButton"
                          :class="{ 'is-open': promptSkillMenuNodeId === node.id }"
                          type="button"
                          :disabled="node.type !== 'image' && node.type !== 'video'"
                          :title="node.type === 'video' ? '选择视频 Skill' : '选择内置 Skill'"
                          @pointerenter="prefetchCanvasSkills"
                          @focus="prefetchCanvasSkills"
                          @pointerdown.stop="rememberPromptCaret"
                          @click.stop="togglePromptSkillMenu(node.id)"
                      >skill</button>
                      <button v-if="(node.type === 'image' || node.type === 'video') && !isAiUpscaleNode(node)" class="creator-home__skillButton" type="button" :disabled="reviewReadOnly" aria-label="打开运镜库" @pointerdown.stop="rememberPromptCaret" @click.stop="openCameraMotionLibrary(node)" data-review-write>运镜</button>
                      <button v-if="supportsCameraSettings(node)" class="canvas-camera-trigger" type="button" :disabled="reviewReadOnly" :class="{ enabled: appliedCameraSettings(node) }" :title="appliedCameraSettings(node) ? '摄像机已开启' : '摄像机已关闭'" aria-label="打开摄像机设置" aria-haspopup="dialog" @pointerdown.stop="rememberPromptCaret" @click.stop="openCameraSettings(node, $event)" data-review-write><img src="../../shared/assets/camera-motion/lens-glass.webp" alt="" /><span v-if="appliedCameraSettings(node)?.body">{{ appliedCameraSettings(node)?.body }}</span></button>
                  </div>
                  <div class="creator-home__rightTools">
                      <button
                          class="creator-home__roundTool"
                          type="button"
                          aria-label="润色提示词"
                          :disabled="promptPolishingNodeId === node.id"
                          @click.stop="polishActiveNodePrompt(node)"
                       data-review-write>
                          <el-icon :class="{ 'is-loading': promptPolishingNodeId === node.id }">
                              <Loading v-if="promptPolishingNodeId === node.id" />
                              <MagicStick v-else />
                          </el-icon>
                      </button>
                      <button class="creator-home__cost" type="button" :title="nodeQuoteError()" aria-label="预计积分" :disabled="isNodeSelectedModelDisabled(node)" @click.stop="refreshNodeQuote(node).catch(() => undefined)">
                          <el-icon><Sunny /></el-icon>
                          <span>{{ nodeQuoteLabel(node) }}</span>
                      </button>
                      <button v-if="node.type === 'image' && getNodeOutputUrl(node)" class="canvas-reverse-prompt" type="button" :disabled="reviewReadOnly || node.status === 'uploading' || !!node.data?.uploadPending || isImagePromptReversing(node)" aria-label="反推提示词" :data-tooltip="isImagePromptReversing(node) ? '反推中…' : '反推提示词'" @click.stop="reverseImagePrompt(node)"><el-icon><Loading v-if="isImagePromptReversing(node)" class="is-loading"/><View v-else /></el-icon></button>
                      <button
                          class="creator-home__submit"
                          :class="{ 'is-loading': node.status === 'running' && !isTaskStatusUncertain(node) }"
                          type="submit"
                          aria-label="开始生成"
                          :title="isNodeSelectedModelDisabled(node) ? getNodeModelDisabledReason(node, String(node.config.model || '')) : '开始生成'"
                          :disabled="node.status === 'running' || node.status === 'uploading' || !!node.data?.uploadPending || isNodeSelectedModelDisabled(node) || !nodeQuoteReady(node)"
                      >
                          <el-icon :class="{ 'is-loading': node.status === 'running' && !isTaskStatusUncertain(node) }">
                              <Loading v-if="node.status === 'running' && !isTaskStatusUncertain(node)" />
                              <Top v-else-if="node.type === 'text' || node.type === 'scene3d' || node.type === 'image'" />
                              <Right v-else />
                          </el-icon>
                      </button>
                  </div>
              </footer>
              <section v-if="promptParamPanelNodeId === node.id && (node.type === 'text' || node.type === 'scene3d')" class="creator-home__paramPanel canvas-prompt-paramPanel" @click.stop>
                <CatalogFields :fields="nodeCatalogFields(node)" :params="node.config.params"
                    :disabled="reviewReadOnly || node.status === 'running'" @change="node.config.params = $event" />
                  <div class="creator-home__paramBlock"><h3>{{ node.type === 'scene3d' ? '3D Make 参数' : '文本生成参数' }}</h3><div class="creator-home__paramGrid">
                  <label v-if="node.type === 'scene3d'"><span>视频时长</span><select :value="node.config.scene3d_duration || 8" aria-label="3D 视频时长" @change="updateNodeConfigFromEvent(node, 'scene3d_duration', $event)"><option :value="5">5 秒</option><option :value="8">8 秒</option><option :value="12">12 秒</option><option :value="20">20 秒</option></select></label>
                  <label v-if="node.type === 'scene3d'"><span>自动生成视频</span><input type="checkbox" :checked="node.config.scene3d_auto_video === true" aria-label="3D生成后自动生成视频" @change="updateNodeConfigFromEvent(node, 'scene3d_auto_video', $event)" /></label>
                  <label v-if="!String(node.config.model).startsWith('hispeed-')"><span>输出长度上限</span><select :value="node.config.max_tokens || 8192" aria-label="文本输出长度上限" @change="updateNodeConfigFromEvent(node, 'max_tokens', $event)"><option :value="2048">简短 · 2K tokens</option><option :value="8192">标准 · 8K tokens</option><option :value="16384">长文 · 16K tokens</option><option v-if="node.type === 'scene3d'" :value="32768">精细建模 · 32K tokens</option></select></label>
                  <label v-if="!String(node.config.model).startsWith('hispeed-') && String(node.config.model).toLowerCase().includes('kimi')"><span>思考深度</span><select :value="node.config.reasoning_effort || 'low'" aria-label="文本思考深度" @change="updateNodeConfigFromEvent(node, 'reasoning_effort', $event)"><option value="low">快速</option><option value="high">深入</option><option value="max">充分</option></select></label>
                </div><p class="canvas-parameter-constraint-hint">长度上限包含模型思考用量；实际按生成消耗结算积分。</p></div>
              </section>
              <section
                  v-if="promptParamPanelNodeId === node.id && node.type === 'video'"
                  class="creator-home__paramPanel canvas-prompt-paramPanel"
                  @click.stop
              >
                  <div class="creator-home__paramBlock">
                      <header class="canvas-video-settings__header">
                          <h3>{{ isVideoEditNode(node) ? '视频编辑参数' : `时长 ${Number(node.config.duration || 5)}S` }}</h3>
                          <button type="button" aria-label="关闭视频参数" @click="promptParamPanelNodeId = ''">×</button>
                      </header>
                      <div class="creator-home__paramGrid">
                          <CatalogFields :fields="nodeCatalogFields(node)" :params="node.config.params"
                    :disabled="reviewReadOnly || node.status === 'running'" @change="node.config.params = $event" />
                  <div class="canvas-video-settings">
                              <div v-if="getNodeDurationOptions(node).length || getNodeVideoParameterConstraint(node, 'duration')" class="canvas-video-setting-row">
                                  <div v-if="getNodeDurationOptions(node).length" class="canvas-video-segmented canvas-video-duration-mode" aria-label="时长设置方式">
                                      <button type="button" class="is-active">手动</button>
                                      <button type="button" disabled title="当前模型暂不支持自动时长">自动</button>
                                  </div>
                                  <div v-if="getNodeDurationOptions(node).length" class="canvas-video-duration-control">
                                      <input
                                          type="range"
                                          :min="0"
                                          :max="getNodeDurationOptions(node).length - 1"
                                          :step="1"
                                          :value="Math.max(0, getNodeDurationOptions(node).indexOf(Number(node.config.duration)))"
                                          aria-label="视频时长"
                                          @input="updateVideoDurationFromEvent(node, $event)"
                                          data-review-write
                                      >
                                      <div class="canvas-video-duration-stepper">
                                          <button type="button" aria-label="减少时长" @click="stepVideoDuration(node, -1)">−</button>
                                          <strong>{{ Number(node.config.duration || getNodeDurationOptions(node)[0]) }}</strong>
                                          <span>S</span>
                                          <button type="button" aria-label="增加时长" @click="stepVideoDuration(node, 1)">+</button>
                                      </div>
                                  </div>
                                  <div v-else class="canvas-video-inherited-value">
                                      <strong>{{ getNodeVideoParameterConstraint(node, 'duration')?.valueLabel }}</strong>
                                      <small>{{ getNodeVideoParameterConstraint(node, 'duration')?.reason }}</small>
                                  </div>
                              </div>

                              <div v-if="getNodeRatioOptions(node).length || getNodeVideoParameterConstraint(node, 'ratio')" class="canvas-video-setting-row">
                                  <span>比例</span>
                                  <div v-if="getNodeRatioOptions(node).length" class="canvas-video-ratio-picker">
                                      <button
                                          v-for="item in getNodeRatioOptions(node)"
                                          :key="item"
                                          type="button"
                                          :class="{ 'is-active': node.config.ratio === item }"
                                          :aria-pressed="node.config.ratio === item"
                                          @click="updateNodeConfig(node, 'ratio', item)"
                                          data-review-write
                                      >
                                          <i :style="imageRatioPreviewStyle(item)"></i>
                                          <b>{{ item === 'adaptive' ? '自适应' : item }}</b>
                                      </button>
                                  </div>
                                  <div v-else class="canvas-video-inherited-value">
                                      <strong>{{ getNodeVideoParameterConstraint(node, 'ratio')?.valueLabel }}</strong>
                                      <small>{{ getNodeVideoParameterConstraint(node, 'ratio')?.reason }}</small>
                                  </div>
                              </div>

                              <div v-if="getNodeResolutionOptions(node).length" class="canvas-video-setting-row">
                                  <span>画质</span>
                                  <div class="canvas-video-segmented">
                                      <button
                                          v-for="item in getNodeResolutionOptions(node)"
                                          :key="item"
                                          type="button"
                                          :class="{ 'is-active': node.config.resolution === item }"
                                          @click="updateNodeConfig(node, 'resolution', item)"
                                          data-review-write
                                      >{{ item.toUpperCase() }}</button>
                                  </div>
                              </div>

                              <div v-if="supportsVideoAudioGeneration(node)" class="canvas-video-setting-row">
                                  <span>音频</span>
                                  <div class="canvas-video-segmented">
                                      <button type="button" :class="{ 'is-active': node.config.generate_audio !== false }" @click="setVideoAudio(node, true)" data-review-write>开启</button>
                                      <button type="button" :class="{ 'is-active': node.config.generate_audio === false }" @click="setVideoAudio(node, false)" data-review-write>关闭</button>
                                  </div>
                              </div>
                          </div>
                          <div v-if="isArkSeedanceModel(node) && !isVideoEditNode(node)" class="canvas-virtual-human-field">
                              <div class="canvas-virtual-human-heading">
                                  <span>人像使用方式</span>
                              </div>
                              <div
                                  class="canvas-portrait-mode-picker"
                                  :class="{ 'is-virtual-only': !supportsRealPortraitMode(node) }"
                                  role="radiogroup"
                                  aria-label="人像使用方式"
                              >
                                  <button
                                      type="button"
                                      class="canvas-portrait-mode-option"
                                      :class="{ 'is-selected': getArkPortraitMode(node) === 'none' }"
                                      role="radio"
                                      :aria-checked="getArkPortraitMode(node) === 'none'"
                                      @click="selectArkPortraitMode(node, 'none')"
                                   data-review-write>
                                      <span class="canvas-portrait-mode-option__icon">—</span>
                                      <span><strong>普通生成</strong><small>不使用人像身份资产</small></span>
                                  </button>
                                  <button
                                      type="button"
                                      class="canvas-portrait-mode-option"
                                      :class="{ 'is-selected': getArkPortraitMode(node) === 'virtual' }"
                                      role="radio"
                                      :aria-checked="getArkPortraitMode(node) === 'virtual'"
                                      @click="selectArkPortraitMode(node, 'virtual')"
                                   data-review-write>
                                      <span class="canvas-portrait-mode-option__icon">◇</span>
                                      <span><strong>虚拟人像</strong><small>使用已授权虚拟角色</small></span>
                                  </button>
                                  <button
                                      v-if="supportsRealPortraitMode(node)"
                                      type="button"
                                      class="canvas-portrait-mode-option"
                                      :class="{ 'is-selected': getArkPortraitMode(node) === 'real' }"
                                      role="radio"
                                      :aria-checked="getArkPortraitMode(node) === 'real'"
                                      @click="selectArkPortraitMode(node, 'real')"
                                   data-review-write>
                                      <span class="canvas-portrait-mode-option__icon">◎</span>
                                      <span><strong>真人人像</strong><small>仅使用已授权真人</small></span>
                                  </button>
                              </div>
                              <small v-if="getArkPortraitMode(node) === 'none'" class="canvas-portrait-mode-hint">
                                  当前不会向模型提交真人或虚拟人像身份资产。
                              </small>
                              <div v-else class="canvas-portrait-asset-step">
                                  <div class="canvas-virtual-human-heading">
                                      <span>
                                          选择已授权{{ getArkPortraitModeLabel(node) }}人像
                                          <small v-if="getArkPortraitMode(node) === 'virtual'">
                                              （可多选，已选 {{ getSelectedArkVirtualHumanAssets(node).length }} 个）
                                          </small>
                                      </span>
                                      <span>
                                          <button class="canvas-portrait-asset-action" type="button" :disabled="arkPortraitAssetState.loading" @click="loadArkPortraitAssets(true)">
                                              {{ arkPortraitAssetState.loading ? '同步中…' : '同步' }}
                                          </button>
                                          <button
                                              v-if="getArkPortraitMode(node) === 'virtual'"
                                              class="canvas-portrait-asset-action"
                                              type="button"
                                              :disabled="arkPortraitUploadState.uploading"
                                              @click="openArkPortraitUpload(node)"
                                           data-review-write>{{ arkPortraitUploadState.uploading ? '上传中…' : '本地添加' }}</button>
                                          <button
                                              v-if="getArkPortraitMode(node) === 'virtual'"
                                              class="canvas-portrait-asset-action"
                                              type="button"
                                              :disabled="arkPortraitUploadState.uploading"
                                              @click="openCanvasPortraitUpload(node)"
                                           data-review-write>{{ portraitUploadPickingTargetId === node.id ? '选择图片…' : '画布添加' }}</button>
                                      </span>
                                  </div>
                                  <button
                                      type="button"
                                      class="canvas-portrait-library-launcher"
                                      @click="openArkPortraitLibrary(node)"
                                      data-review-write
                                  >
                                      <span class="canvas-portrait-library-launcher__thumbs" aria-hidden="true">
                                          <span
                                              v-for="asset in getSelectedArkVirtualHumanAssets(node).slice(0, 4)"
                                              :key="`launcher-${asset.id}`"
                                          >
                                              <img v-if="asset.previewUrl" :src="asset.previewUrl" alt="" loading="lazy" @error="handlePortraitPreviewError">
                                              <b v-else>{{ asset.name.slice(-2) }}</b>
                                          </span>
                                          <span v-if="!getSelectedArkVirtualHumanAssets(node).length" class="is-empty"><el-icon><Folder /></el-icon></span>
                                      </span>
                                      <span>
                                          <strong>打开{{ getArkPortraitModeLabel(node) }}人像资产库</strong>
                                          <small>
                                              {{ getArkPortraitAssetsForMode(node).length }} 个可用
                                              · 已选择 {{ getSelectedArkVirtualHumanAssets(node).length }} 个
                                          </small>
                                      </span>
                                      <em>搜索与管理 →</em>
                                  </button>
                                  <small class="canvas-virtual-human-sync-state">{{ getArkPortraitAssetStatusText(node) }}</small>
                                  <small v-if="arkPortraitUploadState.error" class="canvas-virtual-human-upload-error">{{ publicGenerationError(arkPortraitUploadState.error) }}</small>
                                  <small class="canvas-virtual-human-hint">虚拟人像会上传到当前 Seedance 2.0 平台的专属资产组；火山真人模式仍仅使用已授权真人资产。</small>
                              </div>
                          </div>
                      </div>
                  </div>
              </section>
              <section v-else-if="promptParamPanelNodeId === node.id && node.type === 'music'" class="creator-home__paramPanel canvas-prompt-paramPanel canvas-music-param-panel" @click.stop>
                  <header>
                      <span>
                          <strong>音频参数</strong>
                          <small>{{ getAudioModelParameterHint(node) }}</small>
                      </span>
                      <button type="button" @click="resetMusicVoiceConfig(node)" data-review-write>↻ 一键重置</button>
                  </header>
                  <CatalogFields :fields="nodeCatalogFields(node)" :params="node.config.params"
                    :disabled="reviewReadOnly || node.status === 'running'" @change="node.config.params = $event" />
                  <template v-if="!nodeCatalogFields(node).length">
                  <div class="canvas-music-param-grid">
                      <template v-if="supportsAudioParameter(node, 'music_mode')">
                          <label class="canvas-music-field">
                              <span>创作类型</span>
                              <select v-model="node.config.music_mode" @change="node.config.music_mode === 'instrumental' && (node.config.lyrics = '')" data-review-write>
                                  <option value="song">歌曲（含人声）</option>
                                  <option value="instrumental">纯音乐 / BGM</option>
                              </select>
                          </label>
                          <label class="canvas-music-field" v-if="node.config.music_mode !== 'instrumental'">
                              <span>演唱声线</span>
                              <select v-model="node.config.vocal_gender" data-review-write>
                                  <option value="auto">自动</option><option value="m">男声</option><option value="f">女声</option>
                              </select>
                          </label>
                          <label class="canvas-music-field"><span>歌曲标题</span><input v-model="node.config.music_title" maxlength="100" placeholder="选填" data-review-write></label>
                          <label class="canvas-music-field"><span>音乐风格</span><input v-model="node.config.music_style" maxlength="1000" placeholder="例如：流行、钢琴、温暖" data-review-write></label>
                          <label v-if="node.config.music_mode !== 'instrumental'" class="canvas-music-field is-wide">
                              <span>自定义歌词（留空自动作词）</span>
                              <textarea v-model="node.config.lyrics" rows="5" maxlength="5000" placeholder="可用 [Verse]、[Chorus] 标记段落" data-review-write />
                          </label>
                          <small class="canvas-music-field is-wide">在提示词中描述你想要的音乐。时长由模型决定；重新生成另计一次，查询与下载不增加生成费。</small>
                      </template>
                      <label v-if="supportsAudioParameter(node, 'speaker')" class="canvas-music-field">
                          <span>{{ isClonedAudioModel(node) ? '复刻音色 ID' : '系统音色' }}</span>
                          <input
                              v-if="isClonedAudioModel(node)"
                              :value="node.config.speaker"
                              type="text"
                              placeholder="请输入已训练的 speaker ID"
                              @input="updateMusicConfigFromEvent(node, 'speaker', $event)"
                          >
                          <select v-else :value="node.config.speaker" @change="updateMusicConfigFromEvent(node, 'speaker', $event)" data-review-write>
                              <option value="zh_female_vv_uranus_bigtts">中文女声</option>
                          </select>
                      </label>
                      <label v-if="supportsAudioParameter(node, 'voice_prompt')" class="canvas-music-field is-wide">
                          <span>音色描述</span>
                          <input
                              :value="node.config.voice_prompt"
                              type="text"
                              placeholder="例如：温暖、自然、富有感染力"
                              @input="updateMusicConfigFromEvent(node, 'voice_prompt', $event)"
                          >
                      </label>
                      <label v-if="supportsAudioParameter(node, 'output_format')" class="canvas-music-field">
                          <span>输出格式</span>
                          <select :value="node.config.output_format" @change="updateMusicConfigFromEvent(node, 'output_format', $event)" data-review-write>
                              <option v-for="format in audioOutputFormats" :key="format" :value="format">{{ format.toUpperCase() }}</option>
                          </select>
                      </label>
                      <label v-if="supportsAudioParameter(node, 'sample_rate')" class="canvas-music-field">
                          <span>采样率</span>
                          <select :value="node.config.sample_rate" @change="updateMusicConfigFromEvent(node, 'sample_rate', $event, true)" data-review-write>
                              <option v-for="rate in audioSampleRates" :key="rate" :value="rate">{{ rate }} Hz</option>
                          </select>
                      </label>
                      <label v-if="supportsAudioParameter(node, 'bit_rate')" class="canvas-music-field">
                          <span>比特率</span>
                          <select :value="node.config.bit_rate" @change="updateMusicConfigFromEvent(node, 'bit_rate', $event, true)" data-review-write>
                              <option v-for="rate in audioBitRates" :key="rate" :value="rate">{{ rate / 1000 }} kbps</option>
                          </select>
                      </label>
                  </div>
                  <h4 v-if="supportsAnyAudioParameter(node, ['speed', 'volume', 'pitch'])">声音调节</h4>
                  <label v-if="supportsAudioParameter(node, 'speed')"><span>语速</span><input v-model.number="node.config.speed" type="range" min="0.5" max="2" step="0.05"><em>{{ Number(node.config.speed ?? 1).toFixed(2) }}</em></label>
                  <label v-if="supportsAudioParameter(node, 'volume')"><span>音量</span><input v-model.number="node.config.volume" type="range" min="0.5" max="2" step="0.05"><em>{{ Number(node.config.volume ?? 1).toFixed(2) }}</em></label>
                  <label v-if="supportsAudioParameter(node, 'pitch')"><span>音高</span><input v-model.number="node.config.pitch" type="range" min="-12" max="12" step="1"><em>{{ node.config.pitch ?? 0 }}</em></label>
                  <template v-if="supportsAudioParameter(node, 'emotion')">
                      <h4>情绪</h4>
                      <div class="canvas-music-emotions"><button v-for="emotion in musicEmotionOptions" :key="emotion.value" type="button" :class="{ 'is-active': node.config.emotion === emotion.value }" @click="node.config.emotion = emotion.value" data-review-write>{{ emotion.label }}</button></div>
                  </template>
                  </template>
              </section>
          </form>
          </template>
        </article>

        <div v-if="edgeMenu.visible" class="tap-edge-menu" :style="{ left: edgeMenu.x + 'px', top: edgeMenu.y + 'px' }" @mousedown.stop>
            <button type="button" @click.stop="deleteEdge()" data-review-write>删除连线</button>
        </div>

      </div>

      <aside
        v-if="videoMergePicker.visible"
        class="canvas-video-merge-panel"
        @pointerdown.stop
        @mousedown.stop
        @click.stop
      >
        <header>
          <span>
            <strong>{{ videoMergePicker.resultNodeId ? '编辑合并' : '合并视频' }}</strong>
            <small>点击画布中的视频节点添加或移除，拖动下方片段调整播放顺序</small>
          </span>
          <button type="button" aria-label="关闭合并视频" :disabled="videoMergePicker.busy" @click="closeVideoMergePicker">×</button>
        </header>
        <div v-if="selectedVideoMergeNodes.length" class="canvas-video-merge-list">
          <article
            v-for="(videoNode, index) in selectedVideoMergeNodes"
            :key="videoNode.id"
            draggable="true"
            :class="{ 'is-dragging': videoMergePicker.draggingNodeId === videoNode.id }"
            @dragstart="startVideoMergeDrag(videoNode.id)"
            @dragover.prevent
            @drop.prevent="dropVideoMergeNode(videoNode.id)"
            @dragend="videoMergePicker.draggingNodeId = ''"
          >
            <b>{{ index + 1 }}</b>
            <video :src="getNodeOutputUrl(videoNode)" :poster="getNodeVideoPoster(videoNode) || undefined" muted playsinline preload="metadata"></video>
            <span>
              <strong>{{ videoNode.name || `视频 ${index + 1}` }}</strong>
              <small>拖动改变顺序</small>
            </span>
            <button type="button" aria-label="向前移动" :disabled="index === 0 || videoMergePicker.busy" @click="moveVideoMergeNode(videoNode.id, -1)" data-review-write>↑</button>
            <button type="button" aria-label="向后移动" :disabled="index === selectedVideoMergeNodes.length - 1 || videoMergePicker.busy" @click="moveVideoMergeNode(videoNode.id, 1)" data-review-write>↓</button>
            <button type="button" aria-label="移除此视频" :disabled="videoMergePicker.busy" @click="toggleVideoMergeNode(videoNode.id)">×</button>
          </article>
        </div>
        <div v-else class="canvas-video-merge-empty">
          <el-icon><VideoPlay /></el-icon>
          <span>请在画布中选择至少两个已有内容的视频节点</span>
        </div>
        <p v-if="videoMergePicker.error">{{ publicGenerationError(videoMergePicker.error) }}</p>
        <footer>
          <span>已选择 {{ selectedVideoMergeNodes.length }} 个视频</span>
          <button type="button" :disabled="videoMergePicker.busy" @click="closeVideoMergePicker">取消</button>
          <button
            class="is-primary"
            type="button"
            :disabled="selectedVideoMergeNodes.length < 2 || videoMergePicker.busy"
            @click="mergeSelectedVideoNodes"
           data-review-write>{{ videoMergePicker.busy ? '正在合并…' : videoMergePicker.resultNodeId ? '重新合并' : '合并视频' }}</button>
        </footer>
      </aside>

      <div v-if="mediaPreview.visible" class="tap-media-preview-modal" @click.self="closeMediaPreview">
          <section class="tap-media-preview-dialog" :style="mediaPreviewDialogStyle" @click.stop>
              <div class="tap-media-preview-stage" :class="{ 'is-video': mediaPreview.type === 'video' }">
                  <img v-if="mediaPreview.type === 'image' && mediaPreview.poster && mediaPreview.poster !== mediaPreview.url" class="tap-media-preview-placeholder" :src="mediaPreview.poster" alt="" aria-hidden="true">
                  <img v-if="mediaPreview.type === 'image'" :src="mediaPreview.url" :alt="mediaPreview.title" fetchpriority="high" @load="syncMediaPreviewMetadata">
                  <template v-else>
                    <div class="tap-media-preview-video-frame">
                      <video
                        ref="mediaPreviewVideoRef"
                        :src="mediaPreview.url"
                        :poster="mediaPreview.poster || undefined"
                        playsinline
                        preload="auto"
                        :muted="mediaPreview.muted"
                        @loadedmetadata="retryVideoPreview($event) || syncMediaPreviewMetadata($event)"
                        @error="retryVideoPreview"
                        @durationchange="syncMediaPreviewVideoTime"
                        @timeupdate="syncMediaPreviewVideoTime"
                        @play="mediaPreviewVideoPlaying = true"
                        @pause="mediaPreviewVideoPlaying = false"
                        @ended="mediaPreviewVideoPlaying = false"
                        @click="toggleMediaPreviewVideo"
                      ></video>
                      <button
                        v-if="!mediaPreviewVideoPlaying"
                        class="tap-media-preview-play"
                        type="button"
                        aria-label="播放视频"
                        title="播放视频"
                        @click="toggleMediaPreviewVideo"
                      >
                        <el-icon><VideoPlay /></el-icon>
                      </button>
                    </div>
                    <div class="tap-media-preview-controls">
                      <button type="button" :aria-label="mediaPreviewVideoPlaying ? '暂停视频' : '播放视频'" @click="toggleMediaPreviewVideo">
                        {{ mediaPreviewVideoPlaying ? 'Ⅱ' : '▶' }}
                      </button>
                      <span>{{ formatMediaPreviewTime(mediaPreviewVideoCurrentTime) }}</span>
                      <input
                        type="range"
                        min="0"
                        :max="mediaPreviewVideoDuration || 0"
                        step="0.01"
                        :value="mediaPreviewVideoCurrentTime"
                        aria-label="视频播放进度"
                        @input="seekMediaPreviewVideo"
                      >
                      <span>{{ formatMediaPreviewTime(mediaPreviewVideoDuration) }}</span>
                      <button type="button" :aria-label="mediaPreview.muted ? '开启声音' : '静音'" @click="toggleMediaPreviewVideoMuted">
                        {{ mediaPreview.muted ? '静音' : '声音' }}
                      </button>
                      <button type="button" aria-label="全屏播放" @click="fullscreenMediaPreviewVideo">
                        <el-icon><FullScreen /></el-icon>
                      </button>
                    </div>
                  </template>
              </div>
              <aside class="tap-media-preview-details">
                  <header>
                      <strong>{{ mediaPreviewInfoTitle }}</strong>
                      <button type="button" aria-label="关闭预览" @click="closeMediaPreview">
                          <el-icon><Close /></el-icon>
                      </button>
                  </header>
                  <div class="tap-media-preview-prompt">{{ mediaPreviewDescription }}</div>
                  <h3>信息</h3>
                  <dl>
                      <div><dt>{{ mediaPreviewPrimaryLabel }}</dt><dd>{{ mediaPreview.isComposite ? '视频合并' : mediaPreview.processingLabel || getModelDisplayName(mediaPreview.model) || '—' }}</dd></div>
                      <div v-if="mediaPreview.specializedModel"><dt>处理模型</dt><dd>{{ getModelDisplayName(mediaPreview.specializedModel) }}</dd></div>
                      <div><dt>实际尺寸</dt><dd>{{ mediaPreview.width && mediaPreview.height ? `${mediaPreview.width} × ${mediaPreview.height}` : '—' }}</dd></div>
                      <div><dt>请求比例</dt><dd>{{ mediaPreview.ratio || '—' }}</dd></div>
                      <div><dt>实际比例</dt><dd>{{ previewRatio(mediaPreview.width, mediaPreview.height) }}</dd></div>
                      <div
                        v-if="mediaPreview.ratio && mediaPreview.ratio !== 'adaptive' && mediaPreview.width && mediaPreview.height && previewRatio(mediaPreview.width, mediaPreview.height) !== mediaPreview.ratio"
                        class="is-ratio-warning"
                      ><dt>比例提示</dt><dd>服务商实际输出与请求参数不一致</dd></div>
                      <div><dt>文件大小</dt><dd>{{ mediaPreview.fileSize > 0 ? formatMediaFileSize(mediaPreview.fileSize) : '暂无数据' }}</dd></div>
                      <div><dt>日期</dt><dd>{{ mediaPreview.createdAt ? formatMediaPreviewDate(mediaPreview.createdAt) : '暂无数据' }}</dd></div>
                      <div><dt>创建者</dt><dd>{{ mediaPreview.creator || '—' }}</dd></div>
                  </dl>
                  <button class="tap-media-preview-download" type="button" @click="downloadMediaPreview">下载</button>
              </aside>
          </section>
      </div>

      <!-- Context Menu for Double Click: viewport-positioned, not transformed with the board -->
      <div v-if="contextMenu.visible" class="tap-node-menu" :style="{ left: contextMenu.x + 'px', top: contextMenu.y + 'px', '--canvas-node-menu-top': contextMenu.y + 'px', position: 'absolute', zIndex: 100 }" @mousedown.stop>
          <h3>添加节点</h3>
          <button class="is-active" type="button" @click.stop="createNodeFromMenu('text')" data-review-write>
              <el-icon><MenuIcon /></el-icon>
              <span><strong>文本</strong><small>脚本、广告词、品牌文案</small></span>
          </button>
          <button type="button" @click.stop="createNodeFromMenu('image')" data-review-write>
              <el-icon><Picture /></el-icon>
              <span><strong>图片</strong></span>
          </button>
          <button type="button" @click.stop="createNodeFromMenu('video')" data-review-write>
              <el-icon><VideoPlay /></el-icon>
              <span><strong>视频</strong></span>
          </button>
          <button type="button" @click.stop="createNodeFromMenu('music')" data-review-write>
              <el-icon><Headset /></el-icon>
              <em aria-hidden="true"></em>
              <span><strong>音频</strong></span>
          </button>
          <button type="button" @click.stop="createNodeFromMenu('scene3d')" data-review-write><el-icon><Box /></el-icon><span>3D Make</span></button>
          <button type="button" @click.stop="createElementReplacement()" data-review-write><el-icon><MagicStick /></el-icon><span><strong>元素替换</strong><small>替换视频元素 / 迁移动作与运镜</small></span></button>
          <button type="button" @click.stop="createStoryProductionModule()" data-review-write><el-icon><Film /></el-icon><span><strong>剧本制片</strong><small>分镜、定妆、机位与批量生成</small></span></button>
          <h3>辅助工具</h3>
          <button type="button" @click.stop="openDoodleBoard" data-review-write>
              <el-icon><EditPen /></el-icon>
              <span><strong>涂鸦画板</strong><small>画草图并作为参考图生成</small></span>
          </button>
          <button type="button" @click.stop="startVideoPlaylistFromMenu">
              <el-icon><Film /></el-icon>
              <span><strong>播放列表</strong><small>选择多个视频并按顺序合成</small></span>
          </button>
          <h3>添加资源</h3>
          <button type="button" @click.stop="uploadImages(); closeContextMenu()" data-review-write>
              <el-icon><Upload /></el-icon>
              <span><strong>上传</strong></span>
          </button>
      </div>

      <div v-if="referenceMenu.visible" class="tap-node-menu tap-reference-menu" :style="{ left: referenceMenu.x + 'px', top: referenceMenu.y + 'px', '--canvas-node-menu-top': referenceMenu.y + 'px', position: 'absolute', zIndex: 101 }" @mousedown.stop>
          <h3>引用该节点生成</h3>
          <template v-if="referenceMenuSourceType === 'video'">
          <button class="is-active" type="button" @click.stop="createNodeFromReference('text', 'text_generation')" data-review-write>
              <el-icon><MenuIcon /></el-icon>
              <span><strong>文本生成</strong><small>脚本、广告词、品牌文案</small></span>
          </button>
          <button type="button" @click.stop="createNodeFromReference('music', 'audio_generation')" data-review-write>
              <el-icon><Headset /></el-icon>
              <span><strong>音频生成</strong><small>配音、音效、背景音乐</small></span>
          </button>
          <button type="button" @click.stop="createNodeFromReference('video', 'video_edit')" data-review-write>
              <el-icon><Scissor /></el-icon>
              <span><strong>视频编辑</strong><small>对传入的视频进行编辑</small></span>
          </button>
          </template>
          <template v-else>
          <button class="is-active" type="button" @click.stop="createNodeFromReference('text')" data-review-write>
              <el-icon><MenuIcon /></el-icon>
              <span><strong>文本生成</strong><small>脚本、广告词、品牌文案</small></span>
          </button>
          <button type="button" @click.stop="createNodeFromReference('image')" data-review-write>
              <el-icon><Picture /></el-icon>
              <span><strong>图片生成</strong><small>宣传图、海报、封面</small></span>
          </button>
          <button type="button" @click.stop="createNodeFromReference('video')" data-review-write>
              <el-icon><VideoPlay /></el-icon>
              <span><strong>视频生成</strong><small>动态演绎与镜头生成</small></span>
          </button>
          <button type="button" @click.stop="createNodeFromReference('music')" data-review-write>
              <el-icon><Headset /></el-icon>
              <span><strong>音频生成</strong><small>配音与声音生成</small></span>
          </button>
          </template>
      </div>

      <section v-if="canvasLoadError" class="canvas-load-error" role="alert" @mousedown.stop>
        <p>{{ modelDisplayText(canvasLoadError) }}</p>
        <button type="button" @click="retryCanvasLoad">重新加载画布</button>
      </section>
      <section v-else-if="canvasHydrating && nodes.length === 0" class="canvas-loading-state" role="status" aria-live="polite" aria-label="正在加载画布">
        <i aria-hidden="true" />
      </section>

      <section v-else-if="nodes.length === 0" class="canvas-empty-guide" @mousedown.stop>
        <div v-if="pendingCanvasDrafts.length" class="canvas-pending-drafts">
          <span>还有未同步的画布，可继续编辑：</span>
          <button v-for="draft in pendingCanvasDrafts" :key="draft.id" type="button" @click="openPendingCanvasDraft(draft.id)">恢复 {{ draft.title }}</button>
        </div>
        <CanvasStartGuide v-if="!reviewReadOnly" @create="createNodeFromGuide" @upload="uploadImages('', $event)" @doodle="openDoodleBoard" @story="createStoryProductionModule(true)" @replace="createElementReplacement(true)" />
        <p v-else class="canvas-start-guide__hint">这个画布还没有内容</p>
      </section>
    </div>

    <!-- Canvas navigation -->
    <header class="canvas-topbar" :inert="canvasHistoryOpen || historyRestoring">
      <div class="canvas-brand">
        <div class="canvas-brand-nav">
          <button class="canvas-brand-trigger" type="button" aria-label="画布导航" aria-haspopup="menu">
            <span aria-hidden="true">☰</span>
          </button>
          <nav class="canvas-brand-menu" aria-label="Canvas 导航">
            <button type="button" @click="goBack">返回上一步</button>
            <button type="button" @click="goHome">回到主页</button>
            <button type="button" @click="goAllProjects">全部项目</button>
            <button type="button" @click="logout">退出登录</button>
          </nav>
        </div>
        <button class="canvas-back" type="button" aria-label="返回上一步" title="返回上一步" @click="goBack">
          <el-icon><ArrowLeft /></el-icon>
        </button>
        <input
          v-if="isEditingCanvasTitle"
          ref="canvasTitleInputRef"
          v-model.trim="canvasTitleDraft"
          class="canvas-title-input"
          aria-label="画布名称"
          maxlength="128"
          @keydown.enter.prevent="commitCanvasTitle"
          @keydown.esc.prevent="cancelCanvasTitleEdit"
          @blur="commitCanvasTitle"
        >
        <button v-else class="canvas-title-label" type="button" :title="`${canvasTitle} · 点击重命名`" aria-label="编辑画布名称" :disabled="canvasHydrating && !canvasLocalReady" @click="startCanvasTitleEdit" data-review-write>{{ canvasTitle }}</button>
      </div>
      <div class="canvas-actions">
        <button v-if="!reviewReadOnly && selectedNodeId" class="canvas-chat-button" type="button" :disabled="canvasHydrating" @click="openCanvasShare(selectedNodeId)">分享节点</button>
        <button v-if="!reviewReadOnly" class="canvas-chat-button" type="button" :disabled="canvasHydrating || !nodes.length" @click="openCanvasShare()">分享画布</button>
        <button class="canvas-search-button" :class="{ 'is-active': activeTool === 'search' }" type="button" aria-label="搜索画布节点" title="搜索画布节点（⌘K）" @click="setTool('search')">
          <el-icon><Search /></el-icon>
        </button>
        <button class="canvas-credit-pill" type="button" :title="`${userCreditText} 积分 · ${CREDIT_ACTION_LABEL}`" :aria-label="`${userCreditText} 积分，${CREDIT_ACTION_LABEL}`" @click="openRecharge">
          <svg class="canvas-credit-icon" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M13.5 2 4 14h7l-1 8L20 10h-7l.5-8Z" /></svg>
          <b>{{ userCreditCompactText }}</b>
          <i aria-hidden="true" />
          <span>{{ CREDIT_ACTION_LABEL }}</span>
        </button>
        <button class="canvas-chat-button" type="button" @click="showCanvasChatPlaceholder">
          <el-icon><ChatSquare /></el-icon>
          <span>对话</span>
        </button>
      </div>
    </header>

    <aside class="canvas-video-tool-rail" aria-label="素材库">
      <button type="button" aria-label="素材库" title="素材库" :class="{ 'is-active': assetManagerVisible }" :aria-expanded="assetManagerVisible" @pointerenter="prefetchCanvasAssetManager" @focus="prefetchCanvasAssetManager" @click="assetManagerVisible ? assetManagerVisible = false : openAssetManager()">
        <span class="canvas-video-tool-rail__icon"><el-icon><Folder /></el-icon></span>
        <span>素材库</span>
      </button>
    </aside>

    <section v-if="pendingDraftChoices.length && !canvasHydrating" class="canvas-toast" role="alert">
      本机草稿有冲突，已暂停同步。请选择优先保留的修改，合并保存成功后将清除原草稿。
      <select v-model="selectedDraftChoice" aria-label="优先草稿" style="max-width: 100%">
        <option :value="0">保留当前画布中的修改</option>
        <option v-for="(label, index) in pendingDraftChoices" :key="index" :value="index + 1">{{ label }}</option>
      </select>
      <button type="button" class="canvas-chat-button" @click="exportDraftChoices">导出全部草稿</button>
      <button type="button" class="canvas-chat-button" @click="confirmDraftChoice">确认合并草稿</button>
    </section>
    <section v-else-if="pendingCanvasConflict && !canvasHydrating" class="canvas-toast" role="alert">
      <template v-if="pendingCanvasConflict === 'create'">
        云端已有另一份画布，当前修改尚未同步。
        <button type="button" class="canvas-chat-button" @click="confirmCanvasConflict">另存新画布</button>
      </template>
      <template v-else>
        其他页面也修改了相同内容。合并后冲突部分保留本页修改，原云端版本保留在历史记录中。
        <button type="button" class="canvas-chat-button" @click="confirmCanvasConflict">合并本页修改</button>
      </template>
    </section>
    <section v-if="rejectedSaveNotice && !canvasHydrating && !pendingCanvasConflict" class="canvas-toast" role="alert">
      {{ rejectedSaveNotice }}
      <button type="button" class="canvas-chat-button" @click="exportCanvasDraft">导出草稿 JSON</button>
    </section>
    <CanvasHistoryPanel v-if="canvasHistoryOpen" :workflow-id="currentWorkflowId" :busy="historyRestoring" :error="historyError" @close="canvasHistoryOpen = false" @restore="restoreCanvasRevision" />

    <CanvasAssetManager
      v-if="assetManagerMounted"
      ref="assetManagerRef"
      :visible="assetManagerVisible"
      :nodes="nodes"
      :workflow-id="currentWorkflowId"
      :read-only="reviewReadOnly"
      @ready="handleAssetManagerReady"
      @close="assetManagerVisible = false"
      @import="importManagedAssets"
      @preview="previewManagedAsset"
      @focus="assetManagerVisible = false; focusCanvasToolNode($event)"
    />

    <div class="canvas-bottom-dock">
    <div class="canvas-bottom-tools" role="toolbar" aria-label="画布工具" :inert="canvasHistoryOpen || historyRestoring">
      <div class="canvas-bottom-tools__modes" role="group" aria-label="交互模式">
        <span class="canvas-tool-hint" data-tooltip="选择模式"><button type="button" :class="{ 'is-active': !panToolActive }" :aria-pressed="!panToolActive" aria-label="选择模式" @click="panToolActive = false">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" aria-hidden="true"><path d="m5 3 15 8-7 2-3 8L5 3Z" /></svg>
        </button></span>
        <span class="canvas-tool-hint" data-tooltip="拖动画布（按住空格可临时拖动）"><button type="button" :class="{ 'is-active': panToolActive }" :aria-pressed="panToolActive" aria-label="拖动画布" @click="panToolActive = true">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M8 12V6a1.5 1.5 0 0 1 3 0v5-7a1.5 1.5 0 0 1 3 0v7-5a1.5 1.5 0 0 1 3 0v6-3a1.5 1.5 0 0 1 3 0v6c0 4-2.5 6-6 6h-1c-2.5 0-4-1.5-5.5-3.5L4 13a1.5 1.5 0 0 1 2-2l2 2" /></svg>
        </button></span>
      </div>
      <i class="canvas-bottom-tools__divider" aria-hidden="true" />
      <span class="canvas-tool-hint" data-tooltip="缩小"><button type="button" aria-label="缩小画布" @click="zoomBy(1 / 1.2)">−</button></span>
      <span class="canvas-tool-hint" data-tooltip="恢复 100%"><button class="canvas-zoom-percent" type="button" aria-label="恢复 100% 缩放" @click="resetZoom">{{ zoomPercent }}</button></span>
      <span class="canvas-tool-hint" data-tooltip="放大"><button type="button" aria-label="放大画布" @click="zoomBy(1.2)">+</button></span>
      <span class="canvas-tool-hint" data-tooltip="适应画布（0）"><button type="button" aria-label="适应画布" @click="fitCanvas"><el-icon><FullScreen /></el-icon></button></span>
      <i class="canvas-bottom-tools__divider" aria-hidden="true" />
      <span class="canvas-tool-hint" :data-tooltip="edgesVisible ? '隐藏连线' : '显示连线'"><button type="button" :aria-label="edgesVisible ? '隐藏连线' : '显示连线'" :aria-pressed="edgesVisible" @click="edgesVisible = !edgesVisible"><el-icon><View v-if="edgesVisible" /><Hide v-else /></el-icon></button></span>
      <span class="canvas-tool-hint" :data-tooltip="workspaceTheme === 'dark' ? '切换为浅色' : '切换为深色'"><button type="button" :aria-label="workspaceTheme === 'dark' ? '切换为浅色' : '切换为深色'" @click="toggleWorkspaceTheme"><el-icon><Sunny v-if="workspaceTheme === 'dark'" /><Moon v-else /></el-icon></button></span>
      <i class="canvas-bottom-tools__divider" aria-hidden="true" />
      <span class="canvas-tool-hint" data-tooltip="撤销（⌘Z / Ctrl+Z）"><button type="button" aria-label="撤销" :disabled="reviewReadOnly || !historyAvailability.undo" @click="undoCanvas"><el-icon><RefreshLeft /></el-icon></button></span>
      <span class="canvas-tool-hint" data-tooltip="重做（⌘⇧Z / Ctrl+Shift+Z）"><button type="button" aria-label="重做" :disabled="reviewReadOnly || !historyAvailability.redo" @click="redoCanvas"><el-icon><RefreshRight /></el-icon></button></span>
      <i class="canvas-bottom-tools__divider" aria-hidden="true" />
      <span class="canvas-tool-hint" data-tooltip="快捷键与操作说明（?）">
        <button type="button" aria-label="快捷键与操作说明" aria-controls="canvas-shortcuts" :aria-expanded="shortcutsVisible" :class="{ 'is-active': shortcutsVisible }" @click="shortcutsVisible = !shortcutsVisible">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="2" y="5" width="20" height="14" rx="3" /><path d="M6 9h.01M10 9h.01M14 9h.01M18 9h.01M6 12h.01M10 12h.01M14 12h.01M18 12h.01M8 15h8" /></svg>
        </button>
      </span>
    </div>
      <button class="canvas-character-studio-trigger canvas-director-studio-trigger" type="button" aria-label="3D 导演台" title="3D 导演台" :aria-expanded="directorStudioVisible" :disabled="reviewReadOnly || canvasHistoryOpen || historyRestoring" @click="openDirectorStudio">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="6" width="12" height="12" rx="3"/><path d="m15 10 6-4v12l-6-4M8 9v6M5 12h6"/></svg><span>3D 导演台</span>
      </button>
      <button class="canvas-character-studio-trigger" type="button" aria-label="角色造型室" title="角色造型室" :aria-expanded="characterStudioVisible" :disabled="reviewReadOnly || canvasHistoryOpen || historyRestoring" @click="openCharacterStudio">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="8" r="4"/><path d="M4 21v-2a8 8 0 0 1 16 0v2M19 3v4M17 5h4"/></svg><span>角色造型室</span>
      </button>
    </div>
    <DirectorStudio v-if="directorStudioVisible" :initial="directorStudioInitial" :references="directorReferences" :read-model="directorReadModel" :upload="uploadCharacterImage" :read-image="fetchImageSourceBlob" :save="directorStudio.save" :publish="directorStudio.publish" @close="directorStudioVisible = false" @character="directorStudioVisible = false; openCharacterStudio()" />
    <CharacterStudio v-if="characterStudioMounted" :visible="characterStudioVisible" :nodes="nodes" :models="enabledModels" :readonly="reviewReadOnly" :upload="uploadCharacterImage" :read-image="fetchImageSourceBlob" :generate="characterStudio.generate" :save="characterStudio.save" :quote="characterStudio.quote" :remove-from-library="characterStudio.removeFromLibrary" @close="characterStudioVisible = false" />
    <input ref="assetBatchInputRef" hidden type="file" :accept="assetUploadAccept" multiple @change="handleAssetBatchFiles">

    <section v-if="['search', 'link', 'settings'].includes(activeTool)" class="canvas-quick-tool" @pointerdown.stop @mousedown.stop>
      <header>
        <strong>{{ activeTool === 'search' ? '搜索画布节点' : activeTool === 'link' ? '链接引用' : '节点参数' }}</strong>
        <button type="button" aria-label="关闭快捷工具" @click="closeCanvasToolPanel">×</button>
      </header>
      <template v-if="activeTool === 'search'">
        <div class="canvas-quick-tool__scope">
          <button v-for="item in canvasSearchScopeOptions" :key="item.key" type="button" :class="{ 'is-active': canvasToolSearchScope === item.key }" @click="canvasToolSearchScope = item.key">{{ item.text }}</button>
        </div>
        <input ref="canvasToolSearchRef" v-model.trim="canvasToolQuery" data-review-browse type="search" placeholder="搜索名称或提示词（⌘K）" aria-label="搜索画布节点" @keydown="handleCanvasSearchKeydown">
        <div class="canvas-quick-tool__types">
          <button v-for="item in canvasSearchTypeOptions" :key="item.key" type="button" :class="{ 'is-active': canvasToolTypeFilter === item.key }" @click="canvasToolTypeFilter = item.key">{{ item.text }}</button>
        </div>
        <div v-if="canvasToolSearchResults.length" class="canvas-quick-tool__results">
          <button v-for="(node, index) in canvasToolSearchResults" :key="node.id" type="button" :class="{ 'is-active': canvasToolActiveIndex === index }" @mouseenter="canvasToolActiveIndex = index" @click="focusCanvasToolNode(node)">
            <strong>{{ node.name }}</strong>
            <small>{{ canvasSearchTypeOptions.find((item) => item.key === node.type)?.text }} · {{ canvasSearchNodeSummary(node) }}</small>
          </button>
        </div>
        <p v-else>没有匹配的节点</p>
      </template>
      <template v-else-if="activeTool === 'link'">
        <p>从节点右侧输出端口拖到另一个节点的输入端口，即可建立素材引用；点击连线可删除或调整。</p>
      </template>
      <template v-else>
        <p v-if="selectedNode">已选中“{{ selectedNode.name }}”。模型、比例、清晰度等参数可在节点旁的提示词卡片中调整。</p>
        <p v-else>请先选择一个图片、视频、文本或音频节点，再调整它的模型与生成参数。</p>
      </template>
    </section>

    <section v-if="shortcutsVisible" id="canvas-shortcuts" class="canvas-shortcuts-panel" role="region" aria-labelledby="canvas-shortcuts-title" :inert="canvasHistoryOpen || historyRestoring" @pointerdown.stop @mousedown.stop @keydown.esc.stop.prevent="shortcutsVisible = false">
      <header><div><strong id="canvas-shortcuts-title">快捷键与操作说明</strong><small>鼠标、触控板与常用快捷键</small></div><button type="button" aria-label="关闭快捷键" @click="shortcutsVisible = false">×</button></header>
      <div class="canvas-shortcuts-grid">
        <section v-for="section in canvasShortcutSections" :key="section.title" class="canvas-shortcut-section">
          <h3>{{ section.title }}</h3>
          <div v-for="item in section.items" :key="item.label" class="canvas-shortcut-row">
            <span>{{ item.label }}</span>
            <span class="canvas-shortcut-gesture"><kbd v-for="key in item.keys" :key="key">{{ key }}</kbd><span v-if="item.gesture">{{ item.gesture }}</span></span>
          </div>
        </section>
      </div>
    </section>

    <aside v-if="storyboardVisible" class="canvas-side-panel canvas-storyboard-panel" @pointerdown.stop @mousedown.stop>
      <header><div><strong>分镜视图</strong><small>{{ nodes.filter((node) => !node.data?.hiddenFromCanvas).length }} 个节点 · 按媒介归类</small></div><button type="button" aria-label="关闭分镜视图" @click="storyboardVisible = false">×</button></header>
      <div v-if="storyboardGroups.length" class="canvas-storyboard-groups">
        <section v-for="group in storyboardGroups" :key="group.key">
          <h3>{{ group.text }} <small>{{ group.nodes.length }}</small></h3>
          <button v-for="node in group.nodes" :key="node.id" type="button" @click="focusCanvasToolNode(node); storyboardVisible = true">
            <img v-if="node.type === 'image' && getNodeOutputUrl(node)" :src="getNodeCanvasThumbnailUrl(node)" alt="" loading="lazy" decoding="async">
            <img v-else-if="node.type === 'video' && getNodeVideoPoster(node)" :src="getNodeVideoPoster(node)" alt="" loading="lazy">
            <span v-else class="canvas-storyboard-card__icon"><el-icon><Document v-if="node.type === 'text'" /><Box v-else-if="node.type === 'scene3d'" /><Headset v-else /></el-icon></span>
            <span><strong>{{ node.name }}</strong><small>{{ canvasSearchNodeSummary(node) || getNodeStatusText(node) }}</small></span>
          </button>
        </section>
      </div>
      <p v-else class="canvas-side-panel__empty">暂无节点。按 Tab 可快速添加节点。</p>
    </aside>

    <aside v-if="canvasAssistantVisible" class="canvas-side-panel canvas-assistant-panel" @pointerdown.stop @mousedown.stop>
      <header><div><strong>画布助手</strong><small>执行画布操作，不消耗生成积分</small></div><button type="button" aria-label="关闭画布助手" @click="canvasAssistantVisible = false">×</button></header>
      <div class="canvas-assistant-suggestions">
        <button type="button" @click="runCanvasAssistantCommand('自动整理画布')" data-review-write>自动整理</button>
        <button type="button" @click="runCanvasAssistantCommand('适应全部节点')" data-review-write>适应全部</button>
        <button type="button" @click="runCanvasAssistantCommand(edgesVisible ? '隐藏连线' : '显示连线')" data-review-write>{{ edgesVisible ? '隐藏连线' : '显示连线' }}</button>
      </div>
      <div class="canvas-assistant-messages">
        <p v-for="(message, index) in canvasAssistantMessages" :key="index" :class="'is-' + message.role">{{ message.text }}</p>
      </div>
      <form @submit.prevent="runCanvasAssistantCommand()">
        <textarea v-model.trim="canvasAssistantInput" rows="3" placeholder="例如：整理画布、查找海边、创建一个视频节点" @keydown.enter.exact.prevent="runCanvasAssistantCommand()"></textarea>
        <button type="submit" :disabled="!canvasAssistantInput">执行</button>
      </form>
    </aside>

    <button v-if="minimapVisible" class="canvas-minimap" type="button" aria-label="小地图，点击定位" @click="recenterCanvasFromMinimap">
      <span v-for="node in nodes.filter((item) => !item.data?.hiddenFromCanvas)" :key="node.id" class="canvas-minimap__node" :class="'is-' + node.type" :style="minimapNodeStyle(node)"></span>
      <i class="canvas-minimap__viewport" :style="minimapViewportStyle"></i>
    </button>

    <div
      v-if="portraitLibrary.visible && portraitLibraryTargetNode"
      class="canvas-portrait-library-modal"
      @pointerdown.stop
      @mousedown.stop
      @click.self="closeArkPortraitLibrary"
    >
      <section class="canvas-portrait-library-dialog" role="dialog" aria-modal="true" aria-label="人像资产库">
        <header>
          <div>
            <span class="canvas-portrait-library-kicker">人像素材 · {{ getNodeSelectedModelDisplayName(portraitLibraryTargetNode) }}</span>
            <strong>{{ getArkPortraitModeLabel(portraitLibraryTargetNode) }}人像资产库</strong>
            <small>集中搜索、选择和管理当前模型平台下的人像资产</small>
          </div>
          <button type="button" aria-label="关闭人像资产库" @click="closeArkPortraitLibrary"><el-icon><Close /></el-icon></button>
        </header>

        <div class="canvas-portrait-library-toolbar">
          <label>
            <el-icon><Search /></el-icon>
            <input v-model.trim="portraitLibrary.query" type="search" placeholder="搜索名称、Asset ID 或资产组" aria-label="搜索人像资产">
          </label>
          <select v-model="portraitLibrary.source" aria-label="筛选人像来源">
            <option value="all">全部来源</option>
            <option value="cloud">云端资产</option>
            <option value="manual">本地登记</option>
          </select>
          <button type="button" :disabled="arkPortraitAssetState.loading" @click="loadArkPortraitAssets(true)">
            <el-icon :class="{ 'is-loading': arkPortraitAssetState.loading }"><Loading /></el-icon>
            {{ arkPortraitAssetState.loading ? '同步中…' : '同步资产' }}
          </button>
          <button
            v-if="getArkPortraitMode(portraitLibraryTargetNode) === 'virtual'"
            class="is-primary"
            type="button"
            :disabled="arkPortraitUploadState.uploading"
            @click="openArkPortraitUpload(portraitLibraryTargetNode)"
            data-review-write
          >
            <el-icon><Upload /></el-icon>{{ arkPortraitUploadState.uploading ? '上传中…' : '上传人像' }}
          </button>
        </div>

        <div class="canvas-portrait-library-summary">
          <span>共 {{ portraitLibraryAllAssets.length }} 个资产</span>
          <span>已选择 {{ getSelectedArkVirtualHumanAssets(portraitLibraryTargetNode).length }} 个</span>
          <small>{{ getArkPortraitAssetStatusText(portraitLibraryTargetNode) }}</small>
        </div>

        <div v-if="arkPortraitAssetState.loading && !portraitLibraryAllAssets.length" class="canvas-portrait-library-empty">
          <el-icon class="is-loading"><Loading /></el-icon>
          <strong>正在同步人像资产</strong>
          <small>完成后会自动显示在这里</small>
        </div>
        <div v-else-if="!portraitLibraryAllAssets.length" class="canvas-portrait-library-empty">
          <el-icon><Folder /></el-icon>
          <strong>当前平台暂无可用{{ getArkPortraitModeLabel(portraitLibraryTargetNode) }}人像</strong>
          <small>可先同步云端资产{{ getArkPortraitMode(portraitLibraryTargetNode) === 'virtual' ? '，或上传一张图片创建资产' : '' }}</small>
        </div>
        <div v-else-if="!filteredPortraitLibraryAssets.length" class="canvas-portrait-library-empty">
          <el-icon><Search /></el-icon>
          <strong>没有找到匹配的人像</strong>
          <small>可尝试名称、Asset ID 或切换来源筛选</small>
        </div>
        <div v-else class="canvas-portrait-library-grid" role="listbox" :aria-multiselectable="getArkPortraitMode(portraitLibraryTargetNode) === 'virtual'">
          <article
            v-for="asset in filteredPortraitLibraryAssets"
            :key="`${asset.providerCode}-${asset.id}`"
            :class="{ 'is-selected': isArkPortraitAssetSelected(portraitLibraryTargetNode, asset.id) }"
          >
            <button
              class="canvas-portrait-library-card"
              type="button"
              role="option"
              :aria-selected="isArkPortraitAssetSelected(portraitLibraryTargetNode, asset.id)"
              @click="selectArkPortraitAsset(portraitLibraryTargetNode, asset)"
              data-review-write
            >
              <span class="canvas-portrait-library-thumb">
                <img v-if="asset.previewUrl" :src="asset.previewUrl" :alt="asset.name" loading="lazy" decoding="async" @error="handlePortraitPreviewError">
                <b v-else>{{ asset.name.slice(-2) }}</b>
                <i v-if="isArkPortraitAssetSelected(portraitLibraryTargetNode, asset.id)">✓</i>
              </span>
              <span class="canvas-portrait-library-info">
                <strong>{{ asset.name }}</strong>
                <small>{{ getArkPortraitAssetSourceLabel(asset) }} · {{ asset.status || 'Active' }}</small>
                <code>{{ asset.id }}</code>
              </span>
            </button>
            <button
              v-if="asset.removable"
              class="canvas-portrait-library-delete"
              type="button"
              aria-label="删除本地人像资产"
              @click.stop="deleteArkPortraitAsset(portraitLibraryTargetNode, asset)"
              data-review-write
            >移除</button>
          </article>
        </div>

        <footer>
          <span>
            {{ getArkPortraitMode(portraitLibraryTargetNode) === 'virtual' ? '支持多选' : '真人资产仅可单选' }}
            · 当前已选 {{ getSelectedArkVirtualHumanAssets(portraitLibraryTargetNode).length }} 个
          </span>
          <button class="is-primary" type="button" @click="closeArkPortraitLibrary">完成选择</button>
        </footer>
      </section>
    </div>

    <div v-if="referencePicker.visible" class="canvas-reference-picker-modal" @mousedown.stop @click.self="closeReferencePicker">
      <section class="canvas-reference-picker-dialog" role="dialog" aria-modal="true" aria-label="添加参考素材" @click.stop>
        <header>
          <div><el-icon><Picture /></el-icon><strong>添加参考素材</strong></div>
          <button type="button" aria-label="关闭参考素材选择" @click="closeReferencePicker"><el-icon><Close /></el-icon></button>
        </header>
        <div class="canvas-reference-picker-toolbar">
          <nav aria-label="参考素材来源">
            <button type="button" :class="{ 'is-active': referencePicker.tab === 'canvas' }" @click="selectReferencePickerTab('canvas')">画布节点</button>
            <button type="button" :class="{ 'is-active': referencePicker.tab === 'project' }" @click="selectReferencePickerTab('project')">本项目素材</button>
            <button type="button" :class="{ 'is-active': referencePicker.tab === 'cross-project' }" @click="selectReferencePickerTab('cross-project')">跨项目素材</button>
            <button type="button" :class="{ 'is-active': referencePicker.tab === 'upload' }" @click="selectReferencePickerTab('upload')">本地上传</button>
          </nav>
          <label v-if="referencePicker.tab === 'canvas' || referencePicker.tab === 'project'">
            <el-icon><Search /></el-icon>
            <input v-model.trim="referencePicker.query" type="search" :placeholder="referencePicker.tab === 'canvas' ? '搜索画布节点' : '搜索项目素材'" aria-label="搜索参考素材">
          </label>
        </div>
        <div class="canvas-reference-picker-content">
          <div v-if="referencePicker.tab === 'canvas' && referencePickerCanvasItems.length" class="canvas-reference-picker-grid">
            <button v-for="item in referencePickerCanvasItems" :key="item.nodeId" type="button" :class="{ 'is-selected': isReferencePickerItemSelected(item.url) }" :disabled="isReferencePickerItemSelected(item.url)" @click="selectReferencePickerCanvasItem(item)">
              <span><img :src="item.previewUrl" :alt="item.name"><i v-if="isReferencePickerItemSelected(item.url)">✓</i></span>
              <strong>{{ item.name }}</strong>
              <small v-if="item.nodeId === referencePicker.targetNodeId">当前图片</small>
            </button>
          </div>
          <div v-else-if="referencePicker.tab === 'project' && assetLibrary.loading" class="canvas-reference-picker-empty"><el-icon class="is-loading"><Loading /></el-icon><span>正在加载项目素材…</span></div>
          <div v-else-if="referencePicker.tab === 'project' && referencePickerProjectItems.length" class="canvas-reference-picker-grid">
            <button v-for="asset in referencePickerProjectItems" :key="asset.id" type="button" :class="{ 'is-selected': isReferencePickerItemSelected(asset.url) }" :disabled="isReferencePickerItemSelected(asset.url)" @click="selectReferencePickerProjectItem(asset)">
              <span><img :src="asset.thumbnailUrl || asset.url" :alt="asset.name"><i v-if="isReferencePickerItemSelected(asset.url)">✓</i></span>
              <strong>{{ asset.name }}</strong>
              <small>{{ asset.source === 'upload' ? '已上传' : '已生成' }}</small>
            </button>
          </div>
          <div v-else-if="referencePicker.tab === 'upload'" class="canvas-reference-picker-upload">
            <el-icon><Upload /></el-icon>
            <template v-if="referencePickerTarget?.type === 'video'">
              <strong>从本地选择图片、视频或音频</strong>
              <span>参考音频建议使用 MP3 或 WAV</span>
            </template>
            <template v-else>
              <strong>从本地选择图片</strong>
              <span>支持 JPG、PNG、WebP、GIF、BMP、AVIF</span>
            </template>
            <button type="button" @click="uploadReferenceAsset">{{ referencePickerTarget?.type === 'video' ? '选择素材' : '选择图片' }}</button>
          </div>
          <div v-else-if="referencePicker.tab === 'cross-project'" class="canvas-reference-picker-empty"><el-icon><Folder /></el-icon><strong>暂无可用的跨项目素材</strong><span>跨项目素材接入后会显示在这里</span></div>
          <div v-else class="canvas-reference-picker-empty"><el-icon><Picture /></el-icon><strong>没有可选图片</strong><span>请先在画布中生成图片，或从本地上传</span></div>
        </div>
      </section>
    </div>

    <div v-if="assetLibrary.visible" class="canvas-asset-library-modal" @mousedown.stop @click.self="closeAssetLibrary">
      <section class="canvas-asset-library-dialog">
        <header>
          <div>
            <strong>资产库</strong>
            <span>点击素材可查看完整预览，确认后再添加到画布</span>
          </div>
          <button type="button" aria-label="关闭资产库" @click="closeAssetLibrary"><el-icon><Close /></el-icon></button>
        </header>
        <nav>
          <button v-for="item in assetLibraryKinds" :key="item.key" type="button" :class="{ 'is-active': assetLibrary.kind === item.key }" @click="selectAssetLibraryKind(item.key)">{{ item.text }}</button>
        </nav>
        <div class="canvas-asset-library-toolbar">
          <label><el-icon><Search /></el-icon><input v-model.trim="assetLibraryQuery" data-review-browse type="search" placeholder="搜索当前已加载素材" aria-label="搜索素材"></label>
          <select v-model="assetLibrarySource" aria-label="素材来源"><option value="all">全部来源</option><option value="upload">已上传</option><option value="generated">已生成</option></select>
          <select v-model="assetLibrarySort" aria-label="素材排序"><option value="newest">最新优先</option><option value="oldest">最早优先</option><option value="name">按名称</option></select>
          <div><button type="button" :class="{ 'is-active': assetLibraryView === 'grid' }" @click="assetLibraryView = 'grid'">网格</button><button type="button" :class="{ 'is-active': assetLibraryView === 'list' }" @click="assetLibraryView = 'list'">列表</button></div>
        </div>
        <div v-if="assetLibrary.loading" class="canvas-asset-library-empty"><el-icon class="is-loading"><Loading /></el-icon><span>正在加载资产…</span></div>
        <div v-else-if="assetLibrary.error && !assetLibrary.records.length" class="canvas-asset-library-empty"><el-icon><Folder /></el-icon><span>{{ publicGenerationError(assetLibrary.error) }}</span><button type="button" @click="loadAssetLibrary()">重新加载</button></div>
        <div v-else-if="!assetLibrary.records.length" class="canvas-asset-library-empty"><el-icon><Folder /></el-icon><span>暂无可用资产，可先上传或生成素材</span></div>
        <div v-else-if="!filteredAssetLibraryRecords.length" class="canvas-asset-library-empty"><el-icon><Search /></el-icon><span>当前筛选条件下没有匹配素材</span></div>
        <div v-else class="canvas-asset-library-grid" :class="{ 'is-list': assetLibraryView === 'list' }">
          <button v-for="asset in filteredAssetLibraryRecords" :key="asset.id + '-' + asset.url" type="button" :aria-label="`预览 ${asset.name}`" @click="previewAssetLibraryItem(asset)">
            <span class="canvas-asset-library-thumb">
              <img v-if="(asset.kind === 'image' || asset.kind === 'video') && !asset.previewUnavailable" :src="asset.thumbnailUrl" :alt="asset.name" loading="lazy" decoding="async" @load="handleAssetThumbnailLoaded(asset, $event)" @error="handleAssetThumbnailError(asset, $event)">
              <span v-else-if="asset.kind === 'audio'" class="canvas-asset-library-audio"><el-icon><Headset /></el-icon></span>
              <span v-else class="canvas-asset-library-unavailable"><el-icon><Picture /></el-icon><small>点击重试预览</small></span>
              <em>{{ asset.kind === 'video' ? '视频' : asset.kind === 'audio' ? '音频' : '图片' }}</em>
            </span>
            <strong>{{ asset.name }}</strong>
            <small>{{ asset.source === 'upload' ? '已上传' : '已生成' }} · {{ asset.kind === 'audio' ? '音频' : asset.kind === 'video' ? '视频' : '图片' }}</small>
          </button>
        </div>
        <footer v-if="assetLibrary.records.length" class="canvas-asset-library-footer">
          <span>显示 {{ filteredAssetLibraryRecords.length }} 条 · 已加载 {{ assetLibrary.records.length }}/{{ assetLibrary.total }}</span>
          <button v-if="assetLibrary.page * assetLibrary.pageSize < assetLibrary.total" type="button" :disabled="assetLibrary.loadingMore" @click="loadMoreAssetLibrary">
            <el-icon v-if="assetLibrary.loadingMore" class="is-loading"><Loading /></el-icon>{{ assetLibrary.loadingMore ? '加载中…' : '加载更多' }}
          </button>
          <em v-else>已加载全部</em>
        </footer>
      </section>
    </div>

    <div v-if="assetLibraryPreview" class="canvas-asset-preview-modal" @mousedown.stop @click.self="closeAssetLibraryPreview">
      <section class="canvas-asset-preview-dialog" role="dialog" aria-modal="true" :aria-label="`预览 ${assetLibraryPreview.name}`" @click.stop>
        <div class="canvas-asset-preview-stage">
          <span v-if="assetLibraryPreviewLoading" class="canvas-asset-preview-loading"><el-icon class="is-loading"><Loading /></el-icon>正在加载原始素材…</span>
          <span v-if="assetLibraryPreviewError" class="canvas-asset-preview-error"><el-icon><Picture /></el-icon>{{ modelDisplayText(assetLibraryPreviewError) }}</span>
          <img
            v-if="assetLibraryPreview.kind === 'image' && !assetLibraryPreviewError"
            :src="assetLibraryPreviewUrl"
            :alt="assetLibraryPreview.name"
            fetchpriority="high"
            @load="syncAssetLibraryMediaMetadata(assetLibraryPreview, $event, true)"
            @error="handleAssetPreviewError"
          >
          <video
            v-else-if="assetLibraryPreview.kind === 'video' && !assetLibraryPreviewError"
            :src="assetLibraryPreviewUrl"
            controls
            playsinline
            preload="metadata"
            @loadedmetadata="retryVideoPreview($event) || syncAssetLibraryMediaMetadata(assetLibraryPreview, $event, true)"
            @error="handleAssetVideoError"
          ></video>
          <div v-else-if="assetLibraryPreview.kind === 'audio' && !assetLibraryPreviewError" class="canvas-asset-preview-audio">
            <el-icon><Headset /></el-icon>
            <audio :src="assetLibraryPreviewUrl" controls preload="metadata" @error="handleAssetPreviewError"></audio>
          </div>
        </div>
        <aside>
          <header>
            <div><strong>{{ assetLibraryPreview.name }}</strong><span>{{ assetLibraryPreview.source === 'upload' ? '已上传素材' : '已生成素材' }}</span></div>
            <button type="button" aria-label="关闭素材预览" @click="closeAssetLibraryPreview"><el-icon><Close /></el-icon></button>
          </header>
          <dl>
            <div><dt>类型</dt><dd>{{ assetLibraryPreview.kind === 'video' ? '视频' : assetLibraryPreview.kind === 'audio' ? '音频' : '图片' }}</dd></div>
            <div v-if="assetLibraryPreview.kind !== 'audio'"><dt>尺寸</dt><dd>{{ assetLibraryPreview.width && assetLibraryPreview.height ? `${assetLibraryPreview.width} × ${assetLibraryPreview.height}` : '加载中…' }}</dd></div>
            <div v-if="assetLibraryPreview.kind !== 'audio'"><dt>宽高比</dt><dd>{{ assetLibraryPreviewRatio }}</dd></div>
          </dl>
          <p>将按素材的真实宽高比添加到画布，不会沿用节点之前的生成比例。</p>
          <button class="canvas-asset-preview-use" type="button" :disabled="!!assetLibraryPreviewError" @click="useAssetLibraryPreview" data-review-write>添加到画布</button>
        </aside>
      </section>
    </div>

    <div v-if="imageTransform.visible" class="canvas-image-editor-backdrop" @pointerdown.stop @click.stop>
      <ImageTransformModal
        :source-blob="imageTransform.sourceBlob"
        :title="imageTransform.title"
        :load-error="publicGenerationError(imageTransform.error)"
        @close="closeImageTransform"
        @retry="loadImageTransformSource"
        @save="saveImageTransform"
      />
    </div>

    <div v-if="doodleBoardVisible" class="canvas-image-editor-backdrop canvas-doodle-backdrop" @pointerdown.stop @click.stop>
      <DoodleBoardModal @close="closeDoodleBoard" @save="saveDoodleBoard" />
    </div>

    <div v-if="imageEditor.visible" class="canvas-image-editor-backdrop" @pointerdown.stop @click.stop>
      <ImageEditorModal
        :source-url="imageEditor.sourceUrl"
        :source-blob="imageEditor.sourceBlob"
        :title="imageEditor.title"
        :initial-tool="imageEditor.initialTool"
        :text-edit-cost="imageQuickEditCost"
        @close="closeImageEditor"
        @save="saveImageEditorResult"
        @replace-text="replaceRecognizedImageText"
        @open-special-tool="openImageEditorSpecialTool"
      />
    </div>

    <div v-if="imageOutpaint.visible" class="canvas-image-editor-backdrop" @pointerdown.stop @click.stop>
      <ImageOutpaintModal
        :source-blob="imageOutpaint.sourceBlob"
        :title="imageOutpaint.title"
        :cost="imageOutpaintCost"
        @close="closeImageOutpaint"
        @confirm="confirmImageOutpaint"
      />
    </div>

    <div v-if="imageInpaint.visible" class="canvas-image-editor-backdrop" @pointerdown.stop @click.stop>
      <ImageInpaintModal
        :source-blob="imageInpaint.sourceBlob"
        :mode="imageInpaint.mode"
        :cost="imageInpaintCost"
        @close="closeImageInpaint"
        @confirm="confirmImageInpaint"
      />
    </div>

    <CameraSettingsPanel v-if="cameraSettingsNode" :key="cameraSettingsNode.id" :settings="currentCameraSettings" :remembered="cameraSettingsNode.data?.cameraSelection" :anchor="cameraSettingsAnchor" @close="cameraSettingsNodeId = ''" @apply="saveCameraSettings" />
    <CameraMotionLibrary v-if="cameraMotionNodeId" :storage-key="cameraMotionStorageKey" :readonly="reviewReadOnly" @close="cameraMotionNodeId = ''" @apply="selectCameraMotion" />
    <StoryProductionPanel v-if="storyPanelNode" :key="storyPanelNode.id" :node="storyPanelNode" :nodes="nodes" :models="storyModels" :busy="storyProductionBusy" :readonly="reviewReadOnly" @close="storyPanelNodeId = ''" @start="startStoryProduction" @stop="stopStoryProduction" @focus="focusStoryProductionNode" />
    <input ref="fileInputRef" class="canvas-file-input" type="file" :accept="fileInputAccept" multiple @change="handleImageFiles" @cancel="resetMediaFilePicker">
    <input ref="arkPortraitFileInputRef" class="canvas-file-input" type="file" accept="image/jpeg,image/png,image/webp,image/gif" @change="uploadArkPortraitAsset" data-review-write>
    <section v-if="mediaDownload.active" class="canvas-download-progress" role="status" aria-live="polite">
      <i aria-hidden="true"></i>
      <span>
        <strong>{{ mediaDownloadText }}</strong>
        <small v-if="mediaDownload.phase === 'downloading' && mediaDownload.total">
          {{ Math.round(mediaDownload.loaded / 1024 / 1024 * 10) / 10 }} / {{ Math.round(mediaDownload.total / 1024 / 1024 * 10) / 10 }} MB
        </small>
      </span>
      <em aria-hidden="true"><b :style="{ width: mediaDownload.percent + '%' }"></b></em>
    </section>
  </div>
</template>

<script lang="ts" src="./canvas-page.ts"></script>
<style src="./styles/index.css"></style>

<style scoped>
.tap-node.tap-overview { will-change:auto; backface-visibility:visible; }
.tap-overview-body { box-sizing:border-box; display:grid; place-items:center; overflow:hidden; border:4px solid #666; border-radius:26px; background:#252525; color:#eee; }
.tap-overview-body > img { width:100%; height:100%; min-width:0; min-height:0; object-fit:contain; }
.tap-overview-body > span { max-width:90%; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; font-size:54px; }
.canvas-camera-trigger { position:relative; display:inline-grid; place-items:center; width:32px; height:32px; flex:none; padding:4px; border:0; border-radius:8px; background:transparent; cursor:pointer; }
.canvas-camera-trigger img { width:24px; height:24px; object-fit:contain; }
.canvas-camera-trigger:hover,.canvas-camera-trigger.enabled { background:#87849330; }
.canvas-camera-trigger.enabled:has(span) { display:inline-flex; gap:5px; width:auto; padding-right:8px; color:inherit; }
.canvas-camera-trigger span { max-width:11ch; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; font-size:11px; }
.canvas-camera-trigger.enabled::after { content:''; position:absolute; right:2px; top:2px; width:6px; height:6px; border-radius:50%; background:#dfdfdf; }
.canvas-required-field { color: inherit; font-size: 12px; text-decoration: underline; background: none; border: 0; cursor: pointer; }
.canvas-sticker-option { display:flex; align-items:center; flex-wrap:wrap; gap:6px; margin:6px 10px; font-size:12px; cursor:pointer }
.canvas-sticker-option input { accent-color:#735beb }
.canvas-sticker-option small { opacity:.75 }
.canvas-sticker-format { position:absolute; bottom:3px; left:3px; background:#201d32df; color:white; border-radius:4px; padding:2px 5px; font-size:10px }
.tap-image-version-grid button:has(.canvas-sticker-format) { position:relative }
</style>

<style>
/* Teleported above the canvas so zoom, stacking and strip overflow cannot clip it. */
.el-popper.canvas-reference-hover-preview {
  max-width: min(240px, calc(100vw - 24px));
  padding: 6px;
  border: 1px solid #555;
  border-radius: 12px;
  background: #202020;
  box-shadow: 0 8px 28px #0006;
  pointer-events: none;
}
.canvas-reference-hover-preview img {
  display: block;
  width: auto;
  height: auto;
  max-width: min(228px, calc(100vw - 38px));
  max-height: min(260px, calc(100vh - 40px));
  border-radius: 7px;
  object-fit: contain;
}
</style>
