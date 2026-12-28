<template>
  <section class="video-editor-shell">
    <header class="video-editor-topbar">
      <button type="button" class="video-editor-back" @click="emit('back')">‹ <span>回画布</span></button>
      <button class="video-editor-export" type="button" :disabled="exporting || !clips.length" @click="exportTimeline">
        <el-icon v-if="exporting" class="is-loading"><Loading /></el-icon>
        <el-icon v-else><Upload /></el-icon>
        {{ exporting ? '正在真实渲染…' : '导出' }}
      </button>
    </header>

    <main class="video-editor-workspace" :class="{ 'is-library-collapsed': libraryCollapsed }">
      <nav class="video-editor-nav" aria-label="剪辑素材与工具">
        <button v-for="item in sections" :key="item.key" :class="{ active: activeSection === item.key }" type="button" @click="selectSection(item.key)">
          <el-icon><component :is="item.icon" /></el-icon><span>{{ item.label }}</span>
        </button>
        <button class="video-editor-settings" type="button" title="工程设置" @click="selectSection('settings')"><el-icon><Setting /></el-icon></button>
      </nav>

      <aside v-show="!libraryCollapsed" class="video-editor-library">
        <header><strong>{{ sectionTitle }}</strong><button type="button" aria-label="收起素材栏" @click="libraryCollapsed = true">×</button></header>

        <template v-if="activeSection === 'local' || activeSection === 'project' || activeSection === 'history' || activeSection === 'stock'">
          <div class="video-editor-library-tools">
            <label><el-icon><Search /></el-icon><input v-model="assetQuery" type="search" placeholder="按名称搜索…"></label>
            <select v-model="assetFilter"><option value="all">全部</option><option value="video">视频</option><option value="audio">音频</option></select>
            <button type="button" title="导入素材" @click="fileInput?.click()"><el-icon><FolderAdd /></el-icon></button>
          </div>
          <button v-if="activeSection === 'local'" class="video-editor-import" type="button" :disabled="uploading" @click="fileInput?.click()">
            <el-icon :class="{ 'is-loading': uploading }"><Loading v-if="uploading"/><Plus v-else /></el-icon>
            <span>{{ uploading ? '正在上传到素材库…' : '导入素材' }}</span>
          </button>
          <div v-if="visibleAssets.length" class="video-editor-assets">
            <article v-for="asset in visibleAssets" :key="asset.id" draggable="true" @dragstart="dragAssetId = asset.id" @dblclick="addAsset(asset)">
              <video v-if="asset.kind === 'video'" :src="asset.url" muted preload="metadata" @loadedmetadata="rememberAssetDuration(asset, $event)"></video>
              <div v-else class="video-editor-audio-thumb"><el-icon><Headset /></el-icon><audio :src="asset.url" preload="metadata" @loadedmetadata="rememberAudioDuration(asset, $event)"></audio></div>
              <span><strong>{{ asset.name }}</strong><small>{{ asset.kind === 'video' ? formatTime(asset.duration || 0) : '音频' }}</small></span>
              <button type="button" :title="asset.kind === 'video' ? '添加到主轨' : '添加到音轨'" @click="addAsset(asset)">+</button>
            </article>
          </div>
          <p v-else-if="libraryLoading && activeSection !== 'local'" class="video-editor-empty"><el-icon class="is-loading"><Loading /></el-icon> 正在加载项目素材…</p>
          <p v-else class="video-editor-empty">{{ libraryError && activeSection !== 'local' ? libraryError : activeSection === 'history' ? '暂无生成历史素材' : activeSection === 'stock' ? '素材库中暂无匹配内容' : '暂无素材，可从本地导入视频' }}</p>
        </template>

        <template v-else-if="activeSection === 'audio'">
          <div class="video-editor-tabs"><button class="active">我的音频</button><button>音乐库</button></div>
          <p class="video-editor-hint">将音频添加到独立音轨；起始时间、截取范围和音量会参与最终混音。</p>
          <div class="video-editor-assets">
            <article v-for="asset in audioAssets" :key="asset.id">
              <div class="video-editor-audio-thumb"><el-icon><Headset /></el-icon><audio :src="asset.url" preload="metadata" @loadedmetadata="rememberAudioDuration(asset, $event)"></audio></div>
              <span><strong>{{ asset.name }}</strong><small>{{ formatTime(asset.duration || 0) }}</small></span>
              <button type="button" @click="addAsset(asset)">+</button>
            </article>
          </div>
        </template>

        <template v-else-if="activeSection === 'color'">
          <button class="video-editor-add-effect" type="button" :disabled="!selectedClip" @click="resetColor">恢复原始调色</button>
          <p class="video-editor-hint">选中主轨片段后调节。预览使用浏览器滤镜，导出使用 FFmpeg eq 滤镜写入成片。</p>
          <div v-if="selectedClip" class="video-editor-slider-list">
            <label>亮度 <input v-model.number="selectedClip.brightness" type="range" min="-1" max="1" step="0.05"><b>{{ selectedClip.brightness.toFixed(2) }}</b></label>
            <label>对比度 <input v-model.number="selectedClip.contrast" type="range" min="0" max="3" step="0.05"><b>{{ selectedClip.contrast.toFixed(2) }}</b></label>
            <label>饱和度 <input v-model.number="selectedClip.saturation" type="range" min="0" max="3" step="0.05"><b>{{ selectedClip.saturation.toFixed(2) }}</b></label>
          </div>
        </template>

        <template v-else-if="activeSection === 'filter'">
          <p class="video-editor-hint">滤镜预设会转换成可导出的亮度、对比度和饱和度参数。</p>
          <div class="video-editor-filter-grid">
            <button v-for="preset in filterPresets" :key="preset.name" type="button" :disabled="!selectedClip" @click="applyFilter(preset)"><i :style="{ filter: preset.css }"></i><span>{{ preset.name }}</span></button>
          </div>
        </template>

        <template v-else-if="activeSection === 'text'">
          <button class="video-editor-add-effect" type="button" @click="addText"><el-icon><Plus /></el-icon> 添加文字</button>
          <p class="video-editor-hint">文字在预览画布中实时显示，并通过中文透明字幕层与 FFmpeg overlay 真正写入导出视频。</p>
          <button v-for="item in texts" :key="item.id" class="video-editor-text-item" :class="{ active: selection?.kind === 'text' && selection.id === item.id }" type="button" @click="selection = { kind: 'text', id: item.id }">{{ item.text }}</button>
        </template>

        <template v-else>
          <div class="video-editor-settings-panel">
            <label>画幅<select v-model="ratio"><option value="original">原始画幅</option><option v-for="item in ratios" :key="item">{{ item }}</option></select></label>
            <label>帧率<select v-model.number="fps"><option v-for="item in [24,25,30,50,60]" :key="item" :value="item">{{ item }} fps</option></select></label>
            <p>导出采用 H.264 / AAC、yuv420p，并写入 faststart，兼容网页与移动端播放。</p>
            <h4>快捷键</h4>
            <dl class="video-editor-shortcuts">
              <div><dt>播放 / 暂停</dt><dd>Space</dd></div><div><dt>分割片段</dt><dd>S</dd></div>
              <div><dt>删除元素</dt><dd>Delete</dd></div><div><dt>逐帧移动</dt><dd>← / →</dd></div>
              <div><dt>撤销</dt><dd>⌘ / Ctrl + Z</dd></div><div><dt>恢复</dt><dd>⇧ + ⌘ / Ctrl + Z</dd></div>
            </dl>
          </div>
        </template>
      </aside>

      <section ref="previewPanel" class="video-editor-preview-panel">
        <div class="video-editor-preview" :style="previewRatioStyle" @dragover.prevent @drop="dropAssetOnTimeline">
          <video v-show="trackState.videoVisible" ref="previewVideo" :src="activeClip?.url || ''" playsinline preload="auto" :style="previewFilterStyle" @loadedmetadata="handlePreviewLoaded" @timeupdate="syncFromPreview" @ended="advanceFromClip"></video>
          <div v-if="!activeClip" class="video-editor-preview-empty">
            <el-icon><Film /></el-icon>
            <strong>把视频添加到主轨开始剪辑</strong>
            <small>双击左侧素材，或直接导入本地视频</small>
            <div><button v-if="firstAvailableVideo" type="button" @click="addFirstAvailableVideo">添加项目视频</button><button type="button" @click="fileInput?.click()">导入素材</button></div>
          </div>
          <span v-else-if="!trackState.videoVisible" class="video-editor-preview-empty">主轨预览已隐藏</span>
          <span v-for="item in visibleTexts" :key="item.id" class="video-editor-preview-text" :style="textPreviewStyle(item)" @click.stop="selection = { kind: 'text', id: item.id }">{{ item.text }}</span>
          <audio v-for="track in audioTracks" :key="track.id" :data-editor-audio="track.id" :src="track.url" preload="auto"></audio>
        </div>
        <footer>
          <button v-if="!timecodeEditing" class="video-editor-timecode" type="button" title="点击输入时间码" @click="beginTimecodeEdit">{{ formatTimecode(currentTime) }}</button><input v-else ref="timecodeInput" v-model="timecodeDraft" class="video-editor-timecode-input" aria-label="时间码" @blur="commitPlayheadTime" @keydown.enter.prevent="commitPlayheadTime" @keydown.escape.prevent="timecodeEditing=false"><span>/</span><code>{{ formatTimecode(totalDuration) }}</code>
          <button class="video-editor-play" type="button" :disabled="!clips.length" @click="togglePlayback"><el-icon><VideoPause v-if="playing"/><VideoPlay v-else /></el-icon></button>
          <select v-model.number="fps"><option v-for="item in [24,25,30,50,60]" :key="item" :value="item">{{ item }}fps</option></select>
          <select v-model="quality" aria-label="预览与导出清晰度"><option value="standard">流畅</option><option value="high">高清</option></select>
          <select v-model="ratio" :aria-label="`画幅 ${ratioLabel}`"><option value="original">原始画幅</option><option v-for="item in ratios" :key="item">{{ item }}</option></select>
          <select v-model="previewZoom" aria-label="预览缩放"><option value="fit">适应</option><option v-for="item in [50,75,100,125,150]" :key="item" :value="String(item)">{{ item }}%</option></select>
          <button type="button" title="全屏预览" @click="togglePreviewFullscreen"><el-icon><FullScreen /></el-icon></button>
        </footer>
      </section>

      <aside class="video-editor-properties">
        <template v-if="selectedClip">
          <header><el-icon><Operation /></el-icon><strong>视频片段</strong></header>
          <p v-if="trackState.videoLocked" class="video-editor-locked-hint">主轨已锁定，解锁后才能修改属性</p>
          <fieldset :disabled="trackState.videoLocked">
          <label>片段名称<input v-model="selectedClip.name"></label>
          <p class="video-editor-source-info"><span>原始分辨率</span><strong>{{ selectedClip.sourceWidth && selectedClip.sourceHeight ? `${selectedClip.sourceWidth} × ${selectedClip.sourceHeight}` : '读取中…' }}</strong></p>
          <div class="video-editor-property-pair"><label>入点<input v-model.number="selectedClip.trimStart" type="number" min="0" step="0.01"></label><label>出点<input v-model.number="selectedClip.trimEnd" type="number" :max="selectedClip.sourceDuration" step="0.01"></label></div>
          <label>倍速<select v-model.number="selectedClip.speed"><option v-for="item in [.5,.75,1,1.25,1.5,2]" :key="item" :value="item">{{ item }}×</option></select></label>
          <label>原声 <input v-model.number="selectedClip.volume" type="range" min="0" max="2" step="0.05"><b>{{ Math.round(selectedClip.volume * 100) }}%</b></label>
          <div class="video-editor-property-pair"><label>淡入<input v-model.number="selectedClip.fadeIn" type="number" min="0" :max="clipDuration(selectedClip) / 2" step="0.1"></label><label>淡出<input v-model.number="selectedClip.fadeOut" type="number" min="0" :max="clipDuration(selectedClip) / 2" step="0.1"></label></div>
          <button class="video-editor-danger" type="button" @click="deleteSelection">从时间线删除</button>
          </fieldset>
        </template>
        <template v-else-if="selectedAudio">
          <header><el-icon><Headset /></el-icon><strong>音频片段</strong></header>
          <p v-if="trackState.audioLocked" class="video-editor-locked-hint">音轨已锁定，解锁后才能修改属性</p>
          <fieldset :disabled="trackState.audioLocked">
          <label>开始时间<input v-model.number="selectedAudio.start" type="number" min="0" step="0.01"></label>
          <label>截取起点<input v-model.number="selectedAudio.trimStart" type="number" min="0" step="0.01"></label>
          <label>播放时长<input v-model.number="selectedAudio.duration" type="number" min="0.1" step="0.1"></label>
          <label>音量 <input v-model.number="selectedAudio.volume" type="range" min="0" max="2" step="0.05"><b>{{ Math.round(selectedAudio.volume * 100) }}%</b></label>
          <button class="video-editor-danger" type="button" @click="deleteSelection">从时间线删除</button>
          </fieldset>
        </template>
        <template v-else-if="selectedText">
          <header><el-icon><EditPen /></el-icon><strong>文字属性</strong></header>
          <p v-if="trackState.textLocked" class="video-editor-locked-hint">文字轨已锁定，解锁后才能修改属性</p>
          <fieldset :disabled="trackState.textLocked">
          <label>内容<textarea v-model="selectedText.text" rows="4"></textarea></label>
          <div class="video-editor-property-pair"><label>开始<input v-model.number="selectedText.start" type="number" min="0" step="0.1"></label><label>结束<input v-model.number="selectedText.end" type="number" min="0.1" step="0.1"></label></div>
          <label>字号<input v-model.number="selectedText.fontSize" type="range" min="12" max="160"><b>{{ selectedText.fontSize }}px</b></label>
          <label>颜色<input v-model="selectedText.color" type="color"></label>
          <div class="video-editor-property-pair"><label>水平<input v-model.number="selectedText.x" type="range" min="0" max="1" step="0.01"></label><label>垂直<input v-model.number="selectedText.y" type="range" min="0" max="1" step="0.01"></label></div>
          <button class="video-editor-danger" type="button" @click="deleteSelection">删除文字</button>
          </fieldset>
        </template>
        <template v-else>
          <div class="video-editor-properties-empty"><el-icon><Operation /></el-icon><strong>这里还是空的</strong><p>点击时间线中的元素以编辑其属性</p></div>
        </template>
      </aside>

      <section class="video-editor-timeline" @dragover.prevent @drop="dropAssetOnTimeline">
        <header><strong>时间轴 1</strong><button type="button" title="新建空白时间线" @click="createTimeline">＋</button></header>
        <div class="video-editor-toolbar">
          <button class="active" type="button" title="选择工具已启用" aria-pressed="true"><el-icon><Pointer /></el-icon></button>
          <button type="button" title="在播放头处分割（S）" :disabled="!selectedClip || trackState.videoLocked" @click="splitSelected"><el-icon><Scissor /></el-icon></button>
          <button type="button" title="修剪左侧到播放头" :disabled="!selectedClip || trackState.videoLocked" @click="trimSelected('left')">⟨|</button>
          <button type="button" title="修剪右侧到播放头" :disabled="!selectedClip || trackState.videoLocked" @click="trimSelected('right')">|⟩</button>
          <button type="button" title="链接或取消链接播放头处的元素" :class="{ active: !!selectedGroupId }" :disabled="!selection || selectionLocked" @click="toggleLinkSelection"><el-icon><Link /></el-icon></button>
          <button type="button" title="复制" :disabled="!selection || selectionLocked" @click="duplicateSelection"><el-icon><CopyDocument /></el-icon></button>
          <button type="button" title="删除（Delete）" :disabled="!selection || selectionLocked" @click="deleteSelection"><el-icon><Delete /></el-icon></button>
          <i></i>
          <button type="button" title="在播放头添加或移除标记" @click="toggleMarker"><el-icon><Flag /></el-icon></button>
          <button type="button" title="启用或关闭片段淡入淡出曲线" :class="{ active: !!selectedClip && (selectedClip.fadeIn > 0 || selectedClip.fadeOut > 0) }" :disabled="!selectedClip || trackState.videoLocked" @click="toggleFadeCurve"><el-icon><TrendCharts /></el-icon></button>
          <button type="button" title="撤销" :disabled="!undoStack.length" @click="undo"><el-icon><RefreshLeft /></el-icon></button>
          <button type="button" title="恢复" :disabled="!redoStack.length" @click="redo"><el-icon><RefreshRight /></el-icon></button>
          <span></span>
          <button type="button" :class="{ active: snapping }" title="吸附" @click="snapping = !snapping"><el-icon><Magnet /></el-icon></button>
          <button type="button" title="适应全部时间线" @click="fitTimeline"><el-icon><ScaleToOriginal /></el-icon></button>
          <button type="button" @click="pixelsPerSecond = Math.max(30, pixelsPerSecond - 10)">−</button>
          <input v-model.number="pixelsPerSecond" type="range" min="30" max="180">
          <button type="button" @click="pixelsPerSecond = Math.min(180, pixelsPerSecond + 10)">＋</button>
        </div>
        <div ref="timelineRuler" class="video-editor-ruler" @pointerdown="beginTimelineScrub"><span v-for="mark in rulerMarks" :key="mark.time" :class="{ 'is-frame': mark.frame }" :style="{ left: `${mark.time * pixelsPerSecond}px` }">{{ mark.label }}</span></div>
        <div class="video-editor-track-area" :style="{ '--timeline-width': `${Math.max(900, totalDuration * pixelsPerSecond + 100)}px` }">
          <button v-for="marker in markers" :key="marker.id" class="video-editor-marker" type="button" :title="`标记 ${formatTimecode(marker.time)}`" :style="{ left: `${180 + marker.time * pixelsPerSecond}px` }" @click.stop="seekTo(marker.time)"><el-icon><Flag /></el-icon></button>
          <div class="video-editor-playhead" :style="{ left: `${180 + currentTime * pixelsPerSecond}px` }"><i></i></div>
          <div class="video-editor-track-label"><el-icon><VideoCamera /></el-icon><span>主轨</span><button type="button" :class="{active:trackState.videoLocked}" :title="trackState.videoLocked?'解锁主轨':'锁定主轨'" @click="trackState.videoLocked=!trackState.videoLocked"><el-icon><Lock v-if="trackState.videoLocked"/><Unlock v-else/></el-icon></button><button type="button" :class="{active:!trackState.videoVisible}" :title="trackState.videoVisible?'隐藏主轨预览':'显示主轨预览'" @click="trackState.videoVisible=!trackState.videoVisible"><el-icon><View v-if="trackState.videoVisible"/><Hide v-else/></el-icon></button><button type="button" :class="{active:trackState.videoMuted}" :title="trackState.videoMuted?'恢复主轨原声':'静音主轨原声'" @click="trackState.videoMuted=!trackState.videoMuted"><el-icon><Mute v-if="trackState.videoMuted"/><Microphone v-else/></el-icon></button><button type="button" :class="{active:trackState.solo==='video'}" title="独奏主轨原声" @click="trackState.solo=trackState.solo==='video'?'':'video'">S</button></div>
          <div class="video-editor-track video-editor-video-track">
            <article v-for="clip in clips" :key="clip.id" :draggable="!trackState.videoLocked" :class="{ active: selection?.kind === 'clip' && selection.id === clip.id, linked: !!clip.groupId }" :style="{ width: `${Math.max(54, clipDuration(clip) * pixelsPerSecond)}px` }" @dragstart="dragClipId = clip.id" @dragover.prevent @drop.stop="dropClipBefore(clip.id)" @click="selection = { kind: 'clip', id: clip.id }">
              <span class="video-editor-clip-thumb"><el-icon><VideoCamera /></el-icon></span><strong>{{ clip.name }}</strong><small>{{ formatTime(clipDuration(clip)) }}</small>
            </article>
          </div>
          <div class="video-editor-track-label is-audio"><el-icon><Headset /></el-icon><span>音频</span><button type="button" :class="{active:trackState.audioLocked}" :title="trackState.audioLocked?'解锁音轨':'锁定音轨'" @click="trackState.audioLocked=!trackState.audioLocked"><el-icon><Lock v-if="trackState.audioLocked"/><Unlock v-else/></el-icon></button><button type="button" :class="{active:trackState.audioMuted}" :title="trackState.audioMuted?'恢复音轨':'静音音轨'" @click="trackState.audioMuted=!trackState.audioMuted"><el-icon><Mute v-if="trackState.audioMuted"/><Microphone v-else/></el-icon></button><button type="button" :class="{active:trackState.solo==='audio'}" title="独奏音轨" @click="trackState.solo=trackState.solo==='audio'?'':'audio'">S</button></div>
          <div class="video-editor-track video-editor-audio-track">
            <article v-for="track in audioTracks" :key="track.id" :class="{ active: selection?.kind === 'audio' && selection.id === track.id, linked: !!track.groupId }" :style="{ left: `${track.start * pixelsPerSecond}px`, width: `${Math.max(54, track.duration * pixelsPerSecond)}px` }" @click="selection = { kind: 'audio', id: track.id }"><el-icon><Headset /></el-icon><strong>{{ track.name }}</strong></article>
          </div>
          <div class="video-editor-track-label is-text"><el-icon><EditPen /></el-icon><span>文字</span><button type="button" :class="{active:trackState.textLocked}" :title="trackState.textLocked?'解锁文字轨':'锁定文字轨'" @click="trackState.textLocked=!trackState.textLocked"><el-icon><Lock v-if="trackState.textLocked"/><Unlock v-else/></el-icon></button><button type="button" :class="{active:!trackState.textVisible}" :title="trackState.textVisible?'隐藏文字轨':'显示文字轨'" @click="trackState.textVisible=!trackState.textVisible"><el-icon><View v-if="trackState.textVisible"/><Hide v-else/></el-icon></button></div>
          <div class="video-editor-track video-editor-text-track">
            <article v-for="item in texts" :key="item.id" :class="{ active: selection?.kind === 'text' && selection.id === item.id, linked: !!item.groupId }" :style="{ left: `${item.start * pixelsPerSecond}px`, width: `${Math.max(54, (item.end - item.start) * pixelsPerSecond)}px` }" @click="selection = { kind: 'text', id: item.id }"><strong>{{ item.text }}</strong></article>
          </div>
        </div>
      </section>
    </main>
    <input ref="fileInput" hidden type="file" accept="video/*,audio/*" multiple @change="importFiles">
  </section>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ElIcon, ElMessage } from 'element-plus'
import {
  CopyDocument, Delete, EditPen, Film, Flag, Folder, FolderAdd, FullScreen, Headset,
  Hide, Link, Loading, Lock, Magnet, Microphone, Mute, Operation, Plus, Pointer,
  RefreshLeft, RefreshRight, ScaleToOriginal, Scissor, Search, Setting, Sunny,
  TrendCharts, Unlock, Upload, VideoCamera, VideoPause, VideoPlay, View
} from '@element-plus/icons-vue'
import { authFetch } from '../../../shared/api/auth'
import { canvasApi } from '../../../features/canvas/api/canvas-api'

type EditorAsset = { id: string; nodeId?: string; name: string; kind: 'video' | 'audio'; url: string; duration?: number; width?:number; height?:number; source?:'local'|'project'|'generated'|'stock' }
type Clip = { id:string; assetId:string; sourceNodeId?:string; groupId?:string; name:string; url:string; sourceDuration:number; sourceWidth:number; sourceHeight:number; trimStart:number; trimEnd:number; speed:number; volume:number; brightness:number; contrast:number; saturation:number; fadeIn:number; fadeOut:number }
type AudioTrack = { id:string; assetId:string; groupId?:string; name:string; url:string; start:number; trimStart:number; duration:number; volume:number }
type TextOverlay = { id:string; groupId?:string; text:string; start:number; end:number; x:number; y:number; fontSize:number; color:string }
type TimelineMarker = { id:string; time:number }
type Selection = { kind:'clip'|'audio'|'text'; id:string }
type Snapshot = { clips:Clip[]; audioTracks:AudioTrack[]; texts:TextOverlay[]; markers:TimelineMarker[] }

const props = defineProps<{ projectTitle?: string; workflowId?: string; initialNodeId?: string; assets?: EditorAsset[] }>()
const emit = defineEmits<{ back:[]; exported:[result:any] }>()
const uid = (prefix:string) => `${prefix}-${crypto.randomUUID?.() || `${Date.now()}-${Math.random()}`}`
const sections = [
  { key:'local', label:'本地素材', icon:Film }, { key:'project', label:'项目素材', icon:Folder },
  { key:'history', label:'生成历史', icon:RefreshLeft }, { key:'stock', label:'素材库', icon:VideoCamera },
  { key:'audio', label:'音频', icon:Headset }, { key:'color', label:'调色', icon:Sunny },
  { key:'filter', label:'滤镜', icon:Operation }, { key:'text', label:'文字', icon:EditPen }
]
const sectionNames:Record<string,string> = { local:'本地素材', project:'项目素材', history:'生成历史', stock:'素材库', audio:'音频', color:'调色', filter:'滤镜', text:'文字', settings:'工程设置' }
const ratios = ['16:9','9:16','1:1','4:3','3:4','21:9']
const activeSection = ref('local')
const libraryCollapsed = ref(false)
const ratio = ref('original')
const fps = ref(30)
const quality = ref<'standard'|'high'>('high')
const previewZoom = ref('fit')
const assets = ref<EditorAsset[]>([...(props.assets || [])])
const clips = ref<Clip[]>([])
const audioTracks = ref<AudioTrack[]>([])
const texts = ref<TextOverlay[]>([])
const markers = ref<TimelineMarker[]>([])
const selection = ref<Selection|null>(null)
const previewVideo = ref<HTMLVideoElement>()
const previewPanel = ref<HTMLElement>()
const timecodeInput = ref<HTMLInputElement>()
const timelineRuler = ref<HTMLElement>()
const fileInput = ref<HTMLInputElement>()
const assetQuery = ref('')
const assetFilter = ref('all')
const uploading = ref(false)
const libraryLoading = ref(false)
const libraryError = ref('')
const exporting = ref(false)
const playing = ref(false)
const currentTime = ref(0)
const timecodeEditing = ref(false)
const timecodeDraft = ref('')
const pixelsPerSecond = ref(72)
const snapping = ref(true)
const trackState = ref({ videoLocked:false, audioLocked:false, textLocked:false, videoVisible:true, textVisible:true, videoMuted:false, audioMuted:false, solo:'' as ''|'video'|'audio' })
const dragAssetId = ref('')
const dragClipId = ref('')
const undoStack = ref<Snapshot[]>([])
const redoStack = ref<Snapshot[]>([])
const initialTimelineSeeded = ref(false)
let playbackFrameId = 0
let playbackFrameTimestamp = 0
let queuedSeekFrame = 0
let resumeAfterTimelineScrub = false
let switchingClip = false

const cloneSnapshot = ():Snapshot => JSON.parse(JSON.stringify({ clips:clips.value, audioTracks:audioTracks.value, texts:texts.value, markers:markers.value }))
const restore = (snapshot:Snapshot) => { clips.value=snapshot.clips; audioTracks.value=snapshot.audioTracks; texts.value=snapshot.texts; markers.value=snapshot.markers||[]; selection.value=null; seekTo(Math.min(currentTime.value,totalDuration.value)) }
const checkpoint = () => { undoStack.value.push(cloneSnapshot()); if(undoStack.value.length>40)undoStack.value.shift(); redoStack.value=[] }
const undo = () => { const state=undoStack.value.pop(); if(!state)return; redoStack.value.push(cloneSnapshot()); restore(state) }
const redo = () => { const state=redoStack.value.pop(); if(!state)return; undoStack.value.push(cloneSnapshot()); restore(state) }

const sectionTitle = computed(()=>sectionNames[activeSection.value] || '素材')
const visibleAssets = computed(()=>assets.value.filter(a => {
  const sourceMatches = activeSection.value==='stock' ? a.source==='stock' : activeSection.value==='history' ? a.source==='generated' : activeSection.value==='local' ? a.source==='local'||!a.source : activeSection.value==='project' ? a.source==='project' : false
  return sourceMatches&&(assetFilter.value==='all'||a.kind===assetFilter.value)&&a.name.toLowerCase().includes(assetQuery.value.toLowerCase())
}))
const audioAssets = computed(()=>assets.value.filter(a=>a.kind==='audio'))
const firstAvailableVideo = computed(()=>assets.value.find(asset=>asset.kind==='video'))
const clipDuration = (clip:Clip)=>Math.max(0,(clip.trimEnd-clip.trimStart)/clip.speed)
const totalDuration = computed(()=>clips.value.reduce((sum,clip)=>sum+clipDuration(clip),0))
const clipStarts = computed(()=>{ let t=0; return clips.value.map(clip=>{const start=t;t+=clipDuration(clip);return{clip,start,end:t}}) })
const activeClipEntry = computed(()=>clipStarts.value.find((entry,index)=>currentTime.value>=entry.start && (currentTime.value<entry.end || (index===clipStarts.value.length-1&&currentTime.value<=entry.end))))
const activeClip = computed(()=>activeClipEntry.value?.clip)
const selectedClip = computed(()=>selection.value?.kind==='clip'?clips.value.find(x=>x.id===selection.value?.id):undefined)
const selectedAudio = computed(()=>selection.value?.kind==='audio'?audioTracks.value.find(x=>x.id===selection.value?.id):undefined)
const selectedText = computed(()=>selection.value?.kind==='text'?texts.value.find(x=>x.id===selection.value?.id):undefined)
const selectedItem = computed(()=>selectedClip.value||selectedAudio.value||selectedText.value)
const selectedGroupId = computed(()=>selectedItem.value?.groupId)
const selectionLocked = computed(()=>selection.value?.kind==='clip'?trackState.value.videoLocked:selection.value?.kind==='audio'?trackState.value.audioLocked:selection.value?.kind==='text'?trackState.value.textLocked:false)
const visibleTexts = computed(()=>trackState.value.textVisible?texts.value.filter(x=>currentTime.value>=x.start&&currentTime.value<=x.end):[])
const closestSupportedRatio=(width:number,height:number)=>{if(!(width>0&&height>0))return'16:9';const target=width/height;return ratios.reduce((best,item)=>{const [w,h]=item.split(':').map(Number);const [bestW,bestH]=best.split(':').map(Number);return Math.abs(w/h-target)<Math.abs(bestW/bestH-target)?item:best},ratios[0])}
const exportRatio = computed(()=>ratio.value==='original'?closestSupportedRatio(clips.value[0]?.sourceWidth||16,clips.value[0]?.sourceHeight||9):ratio.value)
const ratioLabel = computed(()=>ratio.value==='original'?(activeClip.value?.sourceWidth&&activeClip.value?.sourceHeight?`原始 ${activeClip.value.sourceWidth}×${activeClip.value.sourceHeight}`:'原始画幅'):ratio.value)
const previewRatioStyle = computed(()=>{const clip=activeClip.value;const [presetW,presetH]=ratio.value==='original'?[clip?.sourceWidth||16,clip?.sourceHeight||9]:ratio.value.split(':').map(Number);const zoom=previewZoom.value==='fit'?1:Number(previewZoom.value)/100;return{aspectRatio:`${presetW}/${presetH}`,transform:`scale(${zoom})`}})
const previewFilterStyle = computed(()=>{const entry=activeClipEntry.value;if(!entry)return{};const duration=clipDuration(entry.clip);const local=Math.max(0,currentTime.value-entry.start);const fadeIn=entry.clip.fadeIn||0;const fadeOut=entry.clip.fadeOut||0;const opacity=Math.max(0,Math.min(1,fadeIn>0?local/fadeIn:1,fadeOut>0?(duration-local)/fadeOut:1));return{filter:`brightness(${Math.max(0,1+entry.clip.brightness)}) contrast(${entry.clip.contrast}) saturate(${entry.clip.saturation})`,opacity:String(opacity)}})
const videoPreviewVolume = (clip:Clip)=>trackState.value.videoMuted||trackState.value.solo==='audio'?0:Math.min(1,clip.volume)
const rulerMarks = computed(()=>Array.from({length:Math.max(8,Math.ceil(totalDuration.value*2)+4)},(_,i)=>({time:i/2,frame:i%2===1,label:i%2===1?`${Math.floor(fps.value/2)}f`:formatRuler(i/2)})))
const filterPresets = [
  {name:'原图',brightness:0,contrast:1,saturation:1,css:'none'}, {name:'清透',brightness:.08,contrast:1.08,saturation:1.08,css:'brightness(1.08) contrast(1.08) saturate(1.08)'},
  {name:'电影',brightness:-.05,contrast:1.25,saturation:.82,css:'brightness(.95) contrast(1.25) saturate(.82)'}, {name:'黑白',brightness:0,contrast:1.15,saturation:0,css:'contrast(1.15) saturate(0)'},
  {name:'复古',brightness:.04,contrast:.92,saturation:.72,css:'brightness(1.04) contrast(.92) saturate(.72)'}, {name:'鲜明',brightness:.02,contrast:1.18,saturation:1.35,css:'brightness(1.02) contrast(1.18) saturate(1.35)'}
]

const formatTime=(seconds:number)=>{const value=Math.max(0,seconds||0);return `${Math.floor(value/60)}:${String(Math.floor(value%60)).padStart(2,'0')}`}
const formatTimecode=(seconds:number)=>{const value=Math.max(0,seconds||0);const frames=Math.floor((value%1)*fps.value);return `${String(Math.floor(value/3600)).padStart(2,'0')}:${String(Math.floor(value/60)%60).padStart(2,'0')}:${String(Math.floor(value)%60).padStart(2,'0')}:${String(frames).padStart(2,'0')}`}
const formatRuler=(value:number)=>`${String(Math.floor(value/60)).padStart(2,'0')}:${String(value%60).padStart(2,'0')}`
const beginTimecodeEdit=()=>{timecodeDraft.value=formatTimecode(currentTime.value);timecodeEditing.value=true;nextTick(()=>{timecodeInput.value?.focus();timecodeInput.value?.select()})}
const commitPlayheadTime=()=>{if(!timecodeEditing.value)return;const parts=timecodeDraft.value.trim().split(':').map(Number);if(parts.length!==4||parts.some(value=>!Number.isFinite(value))){ElMessage.warning('请输入正确的时间码，例如 00:00:03:15');nextTick(()=>timecodeInput.value?.focus());return}const [hours,minutes,seconds,frames]=parts;if(minutes<0||minutes>59||seconds<0||seconds>59||frames<0||frames>=fps.value){ElMessage.warning(`帧数必须小于当前 ${fps.value}fps`);nextTick(()=>timecodeInput.value?.focus());return}timecodeEditing.value=false;seekTo(hours*3600+minutes*60+seconds+frames/fps.value)}
const togglePreviewFullscreen=async()=>{try{if(document.fullscreenElement)await document.exitFullscreen();else await previewPanel.value?.requestFullscreen()}catch{ElMessage.warning('当前浏览器未允许全屏预览')}}
const fitTimeline=()=>{const width=timelineRuler.value?.clientWidth||900;pixelsPerSecond.value=Math.max(30,Math.min(180,(width-48)/Math.max(totalDuration.value,4)))}
const toggleMarker=()=>{const tolerance=.5/fps.value;const existing=markers.value.find(marker=>Math.abs(marker.time-currentTime.value)<=tolerance);checkpoint();if(existing)markers.value=markers.value.filter(marker=>marker.id!==existing.id);else markers.value=[...markers.value,{id:uid('marker'),time:currentTime.value}].sort((a,b)=>a.time-b.time)}
const toggleFadeCurve=()=>{const clip=selectedClip.value;if(!clip||trackState.value.videoLocked)return;checkpoint();if((clip.fadeIn||0)>0||(clip.fadeOut||0)>0){clip.fadeIn=0;clip.fadeOut=0}else{const duration=clipDuration(clip);clip.fadeIn=Math.min(.5,duration/3);clip.fadeOut=Math.min(.5,duration/3)}}
const toggleLinkSelection=()=>{const item=selectedItem.value;if(!item||selectionLocked.value)return;if(item.groupId){checkpoint();const groupId=item.groupId;[...clips.value,...audioTracks.value,...texts.value].filter(entry=>entry.groupId===groupId).forEach(entry=>delete entry.groupId);return}let anchor=currentTime.value;if(selectedClip.value){const range=clipStarts.value.find(entry=>entry.clip.id===selectedClip.value?.id);if(range&&(anchor<range.start||anchor>range.end))anchor=(range.start+range.end)/2}else if(selectedAudio.value&&(anchor<selectedAudio.value.start||anchor>selectedAudio.value.start+selectedAudio.value.duration))anchor=selectedAudio.value.start+selectedAudio.value.duration/2;else if(selectedText.value&&(anchor<selectedText.value.start||anchor>selectedText.value.end))anchor=(selectedText.value.start+selectedText.value.end)/2;const candidates:Array<Clip|AudioTrack|TextOverlay>=[item];audioTracks.value.filter(entry=>anchor>=entry.start&&anchor<=entry.start+entry.duration&&!candidates.includes(entry)).forEach(entry=>candidates.push(entry));texts.value.filter(entry=>anchor>=entry.start&&anchor<=entry.end&&!candidates.includes(entry)).forEach(entry=>candidates.push(entry));const clipAtAnchor=clipStarts.value.find(entry=>anchor>=entry.start&&anchor<=entry.end)?.clip;if(clipAtAnchor&&!candidates.includes(clipAtAnchor))candidates.push(clipAtAnchor);if(candidates.length<2){ElMessage.warning('播放头处没有可与所选元素链接的其他轨道元素');return}checkpoint();const groupId=uid('group');candidates.forEach(entry=>entry.groupId=groupId)}
const textPreviewStyle=(item:TextOverlay)=>({left:`${item.x*100}%`,top:`${item.y*100}%`,fontSize:`${Math.max(12,item.fontSize*.55)}px`,color:item.color})
const selectSection=(key:string)=>{activeSection.value=key;libraryCollapsed.value=false}
const applyMeasuredDuration=(clip:Clip,duration:number)=>{const usedWholeSource=clip.trimStart===0&&(!clip.sourceDuration||Math.abs(clip.trimEnd-clip.sourceDuration)<.12);clip.sourceDuration=duration;if(usedWholeSource)clip.trimEnd=duration;else clip.trimEnd=Math.min(clip.trimEnd,duration)}
const rememberAssetDuration=(asset:EditorAsset,event:Event)=>{const media=event.target as HTMLVideoElement;const duration=media.duration;if(media.videoWidth>0&&media.videoHeight>0){asset.width=media.videoWidth;asset.height=media.videoHeight}if(Number.isFinite(duration)&&duration>0){asset.duration=duration;clips.value.filter(c=>c.assetId===asset.id).forEach(c=>{applyMeasuredDuration(c,duration);c.sourceWidth=media.videoWidth||c.sourceWidth;c.sourceHeight=media.videoHeight||c.sourceHeight});clips.value=[...clips.value]}}
const rememberAudioDuration=(asset:EditorAsset,event:Event)=>{const duration=(event.target as HTMLAudioElement).duration;if(Number.isFinite(duration)&&duration>0){const previous=asset.duration||0;asset.duration=duration;audioTracks.value.filter(track=>track.assetId===asset.id&&(previous<=0||Math.abs(track.duration-previous)<.12)).forEach(track=>track.duration=duration);audioTracks.value=[...audioTracks.value]}}

const addAsset=(asset:EditorAsset)=>{if((asset.kind==='video'&&trackState.value.videoLocked)||(asset.kind==='audio'&&trackState.value.audioLocked)){ElMessage.warning(`${asset.kind==='video'?'主轨':'音轨'}已锁定，请先解锁`);return}checkpoint();if(asset.kind==='video'){const duration=Math.max(.1,asset.duration||0);const clip:Clip={id:uid('clip'),assetId:asset.id,sourceNodeId:asset.nodeId,name:asset.name,url:asset.url,sourceDuration:duration,sourceWidth:asset.width||0,sourceHeight:asset.height||0,trimStart:0,trimEnd:duration,speed:1,volume:1,brightness:0,contrast:1,saturation:1,fadeIn:0,fadeOut:0};clips.value.push(clip);selection.value={kind:'clip',id:clip.id}}else{const start=currentTime.value<totalDuration.value?currentTime.value:0;const track:AudioTrack={id:uid('audio'),assetId:asset.id,name:asset.name,url:asset.url,start,trimStart:0,duration:Math.max(.1,asset.duration||Math.min(30,totalDuration.value||30)),volume:.7};audioTracks.value.push(track);selection.value={kind:'audio',id:track.id}}}
const addFirstAvailableVideo=()=>{const asset=firstAvailableVideo.value;if(!asset)return;initialTimelineSeeded.value=true;addAsset(asset)}
const seedInitialTimeline=()=>{if(initialTimelineSeeded.value||clips.value.length)return;const requested=props.initialNodeId?assets.value.find(item=>item.nodeId===props.initialNodeId&&item.kind==='video'):undefined;if(props.initialNodeId&&!requested)return;const asset=requested||firstAvailableVideo.value;if(!asset)return;initialTimelineSeeded.value=true;activeSection.value='project';addAsset(asset)}
const dropAssetOnTimeline=()=>{const asset=assets.value.find(x=>x.id===dragAssetId.value);dragAssetId.value='';if(asset)addAsset(asset)}
const dropClipBefore=(targetId:string)=>{const source=dragClipId.value;dragClipId.value='';if(trackState.value.videoLocked){ElMessage.warning('主轨已锁定，请先解锁');return}if(!source||source===targetId)return;checkpoint();const from=clips.value.findIndex(x=>x.id===source);const to=clips.value.findIndex(x=>x.id===targetId);const [clip]=clips.value.splice(from,1);clips.value.splice(to,0,clip)}
const splitSelected=()=>{if(trackState.value.videoLocked){ElMessage.warning('主轨已锁定，请先解锁');return}const entry=clipStarts.value.find(x=>x.clip.id===selectedClip.value?.id);if(!entry||currentTime.value<=entry.start+.05||currentTime.value>=entry.end-.05){ElMessage.warning('请把播放头放在所选片段内部再分割');return}checkpoint();const clip=entry.clip;const sourceCut=clip.trimStart+(currentTime.value-entry.start)*clip.speed;const right:Clip={...clip,id:uid('clip'),name:`${clip.name} 2`,trimStart:sourceCut,fadeIn:0};clip.trimEnd=sourceCut;clip.fadeOut=0;const index=clips.value.indexOf(clip);clips.value.splice(index+1,0,right);selection.value={kind:'clip',id:right.id}}
const trimSelected=(side:'left'|'right')=>{if(trackState.value.videoLocked){ElMessage.warning('主轨已锁定，请先解锁');return}const entry=clipStarts.value.find(x=>x.clip.id===selectedClip.value?.id);if(!entry||currentTime.value<=entry.start+.05||currentTime.value>=entry.end-.05){ElMessage.warning('请把播放头放在所选片段内部再修剪');return}checkpoint();const clip=entry.clip;const sourceCut=clip.trimStart+(currentTime.value-entry.start)*clip.speed;if(side==='left'){clip.trimStart=sourceCut;seekTo(entry.start)}else{clip.trimEnd=sourceCut;seekTo(Math.min(currentTime.value,totalDuration.value))}}
const duplicateSelection=()=>{if(!selection.value)return;if(selectionLocked.value){ElMessage.warning('所选轨道已锁定，请先解锁');return}checkpoint();const groupId=selectedGroupId.value;if(groupId){const newGroupId=uid('group');const groupedClips=clips.value.filter(item=>item.groupId===groupId);const shift=groupedClips.reduce((sum,item)=>sum+clipDuration(item),0)||selectedAudio.value?.duration||(selectedText.value?selectedText.value.end-selectedText.value.start:.5);const idMap=new Map<string,string>();const clipCopies=groupedClips.map(item=>{const id=uid('clip');idMap.set(item.id,id);return{...item,id,groupId:newGroupId,name:`${item.name} 副本`}});const lastClipIndex=Math.max(...groupedClips.map(item=>clips.value.indexOf(item)));clips.value.splice(lastClipIndex+1,0,...clipCopies);audioTracks.value.filter(item=>item.groupId===groupId).forEach(item=>{const id=uid('audio');idMap.set(item.id,id);audioTracks.value.push({...item,id,groupId:newGroupId,start:item.start+shift})});texts.value.filter(item=>item.groupId===groupId).forEach(item=>{const id=uid('text');idMap.set(item.id,id);texts.value.push({...item,id,groupId:newGroupId,start:item.start+shift,end:item.end+shift})});selection.value={kind:selection.value.kind,id:idMap.get(selection.value.id)||clipCopies[0]?.id||selection.value.id};return}if(selectedClip.value){const item={...selectedClip.value,id:uid('clip'),name:`${selectedClip.value.name} 副本`};clips.value.splice(clips.value.indexOf(selectedClip.value)+1,0,item);selection.value={kind:'clip',id:item.id}}else if(selectedAudio.value){const item={...selectedAudio.value,id:uid('audio'),start:selectedAudio.value.start+selectedAudio.value.duration};audioTracks.value.push(item);selection.value={kind:'audio',id:item.id}}else if(selectedText.value){const item={...selectedText.value,id:uid('text'),start:selectedText.value.start+.5,end:selectedText.value.end+.5};texts.value.push(item);selection.value={kind:'text',id:item.id}}}
const deleteSelection=()=>{if(!selection.value)return;if(selectionLocked.value){ElMessage.warning('所选轨道已锁定，请先解锁');return}checkpoint();const {kind,id}=selection.value;const groupId=selectedGroupId.value;if(groupId){clips.value=clips.value.filter(x=>x.groupId!==groupId);audioTracks.value=audioTracks.value.filter(x=>x.groupId!==groupId);texts.value=texts.value.filter(x=>x.groupId!==groupId)}else{if(kind==='clip')clips.value=clips.value.filter(x=>x.id!==id);if(kind==='audio')audioTracks.value=audioTracks.value.filter(x=>x.id!==id);if(kind==='text')texts.value=texts.value.filter(x=>x.id!==id)}selection.value=null;seekTo(Math.min(currentTime.value,totalDuration.value))}
const addText=()=>{if(trackState.value.textLocked){ElMessage.warning('文字轨已锁定，请先解锁');return}checkpoint();const start=Math.min(currentTime.value,totalDuration.value);const item:TextOverlay={id:uid('text'),text:'默认文字',start,end:Math.min(totalDuration.value||start+3,start+3),x:.5,y:.82,fontSize:42,color:'#ffffff'};if(item.end<=item.start)item.end=item.start+3;texts.value.push(item);selection.value={kind:'text',id:item.id}}
const createTimeline=()=>{if((clips.value.length||audioTracks.value.length||texts.value.length)&&!window.confirm('新建时间线会清空当前未导出的轨道，是否继续？'))return;checkpoint();initialTimelineSeeded.value=true;clips.value=[];audioTracks.value=[];texts.value=[];markers.value=[];selection.value=null;currentTime.value=0;playing.value=false;switchingClip=false;stopPlaybackClock();if(queuedSeekFrame)cancelAnimationFrame(queuedSeekFrame);queuedSeekFrame=0;previewVideo.value?.pause();pauseAudio()}
const resetColor=()=>{if(!selectedClip.value||trackState.value.videoLocked)return;checkpoint();Object.assign(selectedClip.value,{brightness:0,contrast:1,saturation:1})}
const applyFilter=(preset:typeof filterPresets[number])=>{if(!selectedClip.value||trackState.value.videoLocked)return;checkpoint();Object.assign(selectedClip.value,{brightness:preset.brightness,contrast:preset.contrast,saturation:preset.saturation})}

const seekTo=(time:number,options:{syncTracks?:boolean;immediate?:boolean}={})=>{currentTime.value=Math.max(0,Math.min(totalDuration.value,time));const entry=activeClipEntry.value;const video=previewVideo.value;if(entry&&video&&video.readyState>0){const sourceTime=Math.min(entry.clip.trimEnd,entry.clip.trimStart+(currentTime.value-entry.start)*entry.clip.speed);video.playbackRate=entry.clip.speed;video.volume=videoPreviewVolume(entry.clip);const applySeek=()=>{queuedSeekFrame=0;if(Math.abs(video.currentTime-sourceTime)>.035)video.currentTime=sourceTime};if(options.immediate){if(queuedSeekFrame)cancelAnimationFrame(queuedSeekFrame);applySeek()}else{if(queuedSeekFrame)cancelAnimationFrame(queuedSeekFrame);queuedSeekFrame=requestAnimationFrame(applySeek)}}if(options.syncTracks!==false)syncAudio(false)}
const syncFromPreview=()=>{const video=previewVideo.value;const entry=activeClipEntry.value;if(!video||!entry)return;currentTime.value=Math.min(entry.end,entry.start+(video.currentTime-entry.clip.trimStart)/entry.clip.speed);if(video.currentTime>=entry.clip.trimEnd-.025)advanceFromClip()}
const stopPlaybackClock=()=>{if(playbackFrameId)cancelAnimationFrame(playbackFrameId);playbackFrameId=0;playbackFrameTimestamp=0}
const runPlaybackClock=(timestamp=0)=>{if(!playing.value){stopPlaybackClock();return}if(!playbackFrameTimestamp||timestamp-playbackFrameTimestamp>=1000/30){playbackFrameTimestamp=timestamp;syncFromPreview()}playbackFrameId=requestAnimationFrame(runPlaybackClock)}
const startPlaybackClock=()=>{if(playbackFrameId)return;playbackFrameId=requestAnimationFrame(runPlaybackClock)}
const advanceFromClip=()=>{if(switchingClip)return;const entry=activeClipEntry.value;if(!entry)return;switchingClip=true;const next=clipStarts.value[clipStarts.value.indexOf(entry)+1];if(next){currentTime.value=next.start;nextTick(async()=>{await startPreview();switchingClip=false})}else{playing.value=false;currentTime.value=totalDuration.value;switchingClip=false;stopPlaybackClock();pauseAudio()}}
const startPreview=async()=>{const video=previewVideo.value;const entry=activeClipEntry.value;if(!video||!entry)return;if(video.readyState===0){await new Promise<void>(resolve=>video.addEventListener('loadedmetadata',()=>resolve(),{once:true}))}video.playbackRate=entry.clip.speed;video.volume=videoPreviewVolume(entry.clip);const sourceTime=entry.clip.trimStart+(currentTime.value-entry.start)*entry.clip.speed;if(queuedSeekFrame)cancelAnimationFrame(queuedSeekFrame);queuedSeekFrame=0;if(Math.abs(video.currentTime-sourceTime)>.035)video.currentTime=sourceTime;try{await video.play();playing.value=true;syncAudio(true);startPlaybackClock()}catch{playing.value=false;stopPlaybackClock()}}
const handlePreviewLoaded=()=>{const video=previewVideo.value;const entry=activeClipEntry.value;if(video&&entry){if(Number.isFinite(video.duration)&&video.duration>0)applyMeasuredDuration(entry.clip,video.duration);entry.clip.sourceWidth=video.videoWidth||entry.clip.sourceWidth;entry.clip.sourceHeight=video.videoHeight||entry.clip.sourceHeight;const asset=assets.value.find(item=>item.id===entry.clip.assetId);if(asset){asset.duration=video.duration;asset.width=video.videoWidth;asset.height=video.videoHeight}clips.value=[...clips.value]}seekTo(currentTime.value,{immediate:true});if(playing.value)void startPreview()}
const togglePlayback=()=>{if(playing.value){previewVideo.value?.pause();pauseAudio();playing.value=false;stopPlaybackClock()}else{if(currentTime.value>=totalDuration.value)currentTime.value=0;nextTick(()=>startPreview())}}
const pauseAudio=()=>document.querySelectorAll<HTMLAudioElement>('[data-editor-audio]').forEach(media=>media.pause())
const syncAudio=(play:boolean)=>audioTracks.value.forEach(track=>{const media=document.querySelector<HTMLAudioElement>(`[data-editor-audio="${track.id}"]`);if(!media)return;if(trackState.value.audioMuted||trackState.value.solo==='video'){media.pause();return}const local=currentTime.value-track.start;if(local>=0&&local<track.duration){media.volume=Math.min(1,track.volume);media.currentTime=Math.max(0,track.trimStart+local);if(play)void media.play().catch(()=>undefined)}else media.pause()})
const scrubTimelineAt=(clientX:number,syncTracks=false)=>{const rect=timelineRuler.value?.getBoundingClientRect();if(!rect)return;const raw=(clientX-rect.left)/pixelsPerSecond.value;seekTo(snapping.value?Math.round(raw*fps.value)/fps.value:raw,{syncTracks})}
const finishTimelineScrub=(event:PointerEvent)=>{scrubTimelineAt(event.clientX,true);window.removeEventListener('pointermove',moveTimelineScrub);window.removeEventListener('pointerup',finishTimelineScrub);window.removeEventListener('pointercancel',finishTimelineScrub);if(resumeAfterTimelineScrub){resumeAfterTimelineScrub=false;void startPreview()}}
const moveTimelineScrub=(event:PointerEvent)=>{event.preventDefault();scrubTimelineAt(event.clientX,false)}
const beginTimelineScrub=(event:PointerEvent)=>{if(event.button!==0)return;resumeAfterTimelineScrub=playing.value;if(playing.value){previewVideo.value?.pause();pauseAudio();playing.value=false;stopPlaybackClock()}scrubTimelineAt(event.clientX,false);window.addEventListener('pointermove',moveTimelineScrub,{passive:false});window.addEventListener('pointerup',finishTimelineScrub,{once:true});window.addEventListener('pointercancel',finishTimelineScrub,{once:true})}

const importFiles=async(event:Event)=>{const input=event.target as HTMLInputElement;const files=Array.from(input.files||[]);input.value='';if(!files.length)return;uploading.value=true;try{for(const file of files){if(!file.type.startsWith('video/')&&!file.type.startsWith('audio/'))continue;const stored=await canvasApi.uploadMedia(file,{workflowId:props.workflowId,nodeType:file.type.startsWith('audio/')?'music':'video'});const asset:EditorAsset={id:`file-${stored.file_id}`,name:stored.filename||file.name,kind:file.type.startsWith('audio/')?'audio':'video',url:stored.url,duration:Number(stored.duration||0)||undefined,source:'local'};assets.value.unshift(asset);if(asset.kind==='video'&&!clips.value.length){initialTimelineSeeded.value=true;addAsset(asset)}}}catch(error:any){ElMessage.error(error?.message||'素材上传失败')}finally{uploading.value=false}}
const mergeEditorAssets=(incoming:EditorAsset[])=>{const merged=new Map(assets.value.map(item=>[item.id,item]));for(const candidate of incoming){const duplicate=[...merged.values()].find(item=>item.kind===candidate.kind&&item.url===candidate.url);if(duplicate){merged.set(duplicate.id,{...duplicate,...candidate,id:duplicate.id,nodeId:candidate.nodeId||duplicate.nodeId});continue}merged.set(candidate.id,candidate)}assets.value=[...merged.values()]}
const loadProjectMediaAssets=async()=>{libraryLoading.value=true;libraryError.value='';try{const response=await authFetch('/api/assets/library?kind=all&page=1&page_size=100');const body=await response.json();if(!response.ok||body.code!==200)throw new Error(body.message||'项目素材加载失败');const records=Array.isArray(body.data?.records)?body.data.records:[];mergeEditorAssets(records.flatMap((record:any)=>{const kind=record?.kind==='video'?'video':record?.kind==='audio'?'audio':'';const url=String(record?.url||'').trim();if(!kind||!url)return[];return[{id:`library-${kind}-${record.id}`,name:String(record.name||`${kind==='video'?'视频':'音频'}素材`),kind,url,duration:Number(record.duration||0)||undefined,source:record.source==='generated'?'generated':'project'} as EditorAsset]}))}catch(error:any){libraryError.value=error?.message||'项目素材加载失败，可导入本地素材'}finally{libraryLoading.value=false;seedInitialTimeline()}}
const normalizeTimeline=()=>{if(!trackState.value.videoVisible)throw new Error('主轨已隐藏，请恢复显示后再导出');for(const clip of clips.value){clip.trimStart=Math.max(0,clip.trimStart);clip.trimEnd=Math.min(clip.sourceDuration||clip.trimEnd,clip.trimEnd);if(!clip.sourceDuration||clip.trimEnd<=clip.trimStart)throw new Error(`“${clip.name}”的裁剪范围无效，请等待素材时长读取完成`);const half=clipDuration(clip)/2;clip.fadeIn=Math.max(0,Math.min(half,clip.fadeIn||0));clip.fadeOut=Math.max(0,Math.min(half,clip.fadeOut||0))}for(const text of texts.value){if(!text.text.trim()||text.end<=text.start)throw new Error('文字内容或显示时间无效')}for(const audio of audioTracks.value){if(audio.duration<=0)throw new Error('音频播放时长无效')}}
const exportTimeline=async()=>{if(exporting.value||!clips.value.length)return;try{normalizeTimeline();exporting.value=true;playing.value=false;previewVideo.value?.pause();pauseAudio();stopPlaybackClock();const videoSoundEnabled=!trackState.value.videoMuted&&trackState.value.solo!=='audio';const audioEnabled=!trackState.value.audioMuted&&trackState.value.solo!=='video';const response=await authFetch('/api/media/render-timeline',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({clips:clips.value.map(c=>({id:c.id,url:c.url,source_node_id:c.sourceNodeId||null,trim_start:c.trimStart,trim_end:c.trimEnd,speed:c.speed,volume:videoSoundEnabled?c.volume:0,brightness:c.brightness,contrast:c.contrast,saturation:c.saturation,fade_in:c.fadeIn,fade_out:c.fadeOut})),audio_tracks:audioEnabled?audioTracks.value.map(a=>({id:a.id,url:a.url,start:a.start,trim_start:a.trimStart,duration:a.duration,volume:a.volume})):[],text_overlays:trackState.value.textVisible?texts.value.map(t=>({id:t.id,text:t.text.trim(),start:t.start,end:t.end,x:t.x,y:t.y,font_size:t.fontSize,color:t.color})):[],ratio:exportRatio.value,resolution_mode:ratio.value==='original'?'source':'preset',fps:fps.value,quality:quality.value,title:`${props.projectTitle||'Canvas'} 剪辑成片`})});const payload=await response.json();if(!response.ok||payload.code!==200||!payload.data?.video_url)throw new Error(payload.message||payload.detail||'视频渲染失败');emit('exported',payload.data)}catch(error:any){ElMessage.error(error?.message||'视频导出失败')}finally{exporting.value=false}}

const handleEditorKeydown=(event:KeyboardEvent)=>{const target=event.target as HTMLElement|null;const tag=target?.tagName?.toLowerCase();if(target?.isContentEditable||tag==='input'||tag==='textarea'||tag==='select')return;const command=event.metaKey||event.ctrlKey;if(command&&(event.key.toLowerCase()==='z'||event.key.toLowerCase()==='y')){event.preventDefault();if(event.key.toLowerCase()==='y'||event.shiftKey)redo();else undo();return}if(event.code==='Space'){event.preventDefault();togglePlayback();return}if(event.key.toLowerCase()==='s'){event.preventDefault();splitSelected();return}if(event.key==='Delete'||event.key==='Backspace'){event.preventDefault();deleteSelection();return}if(event.key==='ArrowLeft'||event.key==='ArrowRight'){event.preventDefault();seekTo(currentTime.value+(event.key==='ArrowRight'?1:-1)/fps.value)}}

watch(()=>activeClip.value?.id,()=>nextTick(()=>seekTo(currentTime.value)))
watch(trackState,()=>{const entry=activeClipEntry.value;if(entry&&previewVideo.value)previewVideo.value.volume=videoPreviewVolume(entry.clip);syncAudio(playing.value)},{deep:true})
watch([clips,audioTracks,texts],()=>{}, {deep:true})
watch(()=>props.assets,(incoming)=>mergeEditorAssets([...(incoming||[])]),{deep:true,immediate:true})
watch([()=>props.initialNodeId,assets],seedInitialTimeline,{immediate:true})
onMounted(()=>{window.addEventListener('keydown',handleEditorKeydown);void loadProjectMediaAssets()})
onBeforeUnmount(()=>{window.removeEventListener('keydown',handleEditorKeydown);window.removeEventListener('pointermove',moveTimelineScrub);window.removeEventListener('pointerup',finishTimelineScrub);window.removeEventListener('pointercancel',finishTimelineScrub);if(queuedSeekFrame)cancelAnimationFrame(queuedSeekFrame);stopPlaybackClock();previewVideo.value?.pause();pauseAudio()})
</script>

<style scoped>
.video-editor-shell{position:fixed;inset:0;z-index:10000;display:flex;flex-direction:column;background:#101010;color:#f5f5f5;font-family:Inter,"PingFang SC",sans-serif}.video-editor-topbar{height:72px;display:flex;align-items:center;gap:18px;padding:0 18px;border-bottom:1px solid #303030;background:#171717}.video-editor-topbar button{color:inherit}.video-editor-back{display:flex;align-items:center;gap:8px;border:0;background:none;font-size:25px}.video-editor-back span{font-size:16px}.video-editor-topbar>div{display:grid;gap:3px}.video-editor-topbar strong{font-size:16px}.video-editor-topbar small{color:#777}.video-editor-export{margin-left:auto;display:flex;align-items:center;gap:8px;border:0;border-radius:12px;background:#f5f5f5!important;color:#111!important;padding:12px 22px;font-weight:700}.video-editor-export:disabled{opacity:.55}.video-editor-workspace{min-height:0;flex:1;display:grid;grid-template-columns:104px 350px minmax(480px,1fr) 340px;grid-template-rows:minmax(330px,1fr) 326px;gap:10px;padding:10px;background:#0d0d0d}.video-editor-nav{grid-row:1/3;display:flex;flex-direction:column;align-items:stretch;padding:8px;border:1px solid #303030;border-radius:14px;background:#171717}.video-editor-nav button{height:66px;display:grid;place-items:center;gap:5px;border:0;border-radius:12px;background:transparent;color:#8a8a8a;font-size:12px}.video-editor-nav button .el-icon{font-size:22px}.video-editor-nav button.active{background:#303030;color:white}.video-editor-nav .video-editor-settings{margin-top:auto}.video-editor-library{grid-row:1/3;min-width:0;overflow:auto;border:1px solid #303030;border-radius:14px;background:#171717}.video-editor-library>header{height:64px;display:flex;align-items:center;padding:0 22px;border-bottom:1px solid #303030;font-size:18px}.video-editor-library>header button{margin-left:auto;border:0;background:none;color:#777;font-size:24px}.video-editor-library-tools{display:grid;grid-template-columns:1fr 78px 42px;gap:8px;padding:20px}.video-editor-library-tools label{display:flex;align-items:center;gap:7px;min-width:0;border:1px solid #383838;border-radius:9px;padding:0 10px}.video-editor-library-tools input,.video-editor-library-tools select{min-width:0;border:0;background:none;color:white}.video-editor-library-tools select,.video-editor-library-tools button{border:1px solid #383838;border-radius:9px;background:#242424;color:#ddd}.video-editor-import{height:112px;margin:0 20px 16px;width:calc(100% - 40px);display:grid;place-items:center;gap:6px;border:1px dashed #444;border-radius:12px;background:#232323;color:#ddd}.video-editor-import .el-icon{font-size:25px}.video-editor-assets{display:grid;gap:8px;padding:0 16px 18px}.video-editor-assets article{display:grid;grid-template-columns:74px 1fr 28px;align-items:center;gap:10px;padding:7px;border:1px solid transparent;border-radius:10px;background:#202020}.video-editor-assets article:hover{border-color:#555}.video-editor-assets video,.video-editor-audio-thumb{width:74px;height:48px;object-fit:cover;border-radius:7px;background:#0b0b0b}.video-editor-audio-thumb{display:grid;place-items:center;color:#8aa8ff}.video-editor-assets span{min-width:0}.video-editor-assets strong,.video-editor-assets small{display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.video-editor-assets small{margin-top:4px;color:#777}.video-editor-assets article>button{border:1px solid #4b4b4b;border-radius:50%;background:#2d2d2d;color:white;width:28px;height:28px}.video-editor-empty{margin:40px 20px;padding:28px;border:1px dashed #3a3a3a;border-radius:12px;text-align:center;color:#777}.video-editor-tabs{display:flex;gap:8px;padding:18px}.video-editor-tabs button{border:0;border-radius:8px;background:#252525;color:#777;padding:9px 14px}.video-editor-tabs button.active{background:#eee;color:#111}.video-editor-hint{margin:0 18px 18px;color:#888;line-height:1.65;font-size:13px}.video-editor-add-effect{display:flex;align-items:center;justify-content:center;gap:7px;width:calc(100% - 36px);margin:18px;height:48px;border:1px solid #444;border-radius:10px;background:#282828;color:#eee}.video-editor-slider-list{display:grid;gap:20px;padding:10px 20px}.video-editor-slider-list label{display:grid;grid-template-columns:58px 1fr 42px;align-items:center;gap:8px;color:#aaa}.video-editor-slider-list b{font-size:11px;text-align:right}.video-editor-filter-grid{display:grid;grid-template-columns:repeat(2,1fr);gap:12px;padding:0 18px}.video-editor-filter-grid button{display:grid;gap:7px;border:0;background:transparent;color:#aaa}.video-editor-filter-grid i{height:72px;border-radius:9px;background:linear-gradient(135deg,#806c4c,#b5c7a1 55%,#384839)}.video-editor-text-item{display:block;width:calc(100% - 36px);margin:8px 18px;padding:14px;border:1px solid #333;border-radius:9px;background:#222;color:#ddd;text-align:left}.video-editor-text-item.active{border-color:#fff}.video-editor-settings-panel{display:grid;gap:18px;padding:22px}.video-editor-settings-panel label{display:grid;gap:8px}.video-editor-settings-panel select{height:42px;border:1px solid #444;border-radius:8px;background:#222;color:white;padding:0 10px}.video-editor-settings-panel p{color:#777;line-height:1.7}.video-editor-preview-panel,.video-editor-properties,.video-editor-timeline{border:1px solid #303030;border-radius:14px;background:#171717;overflow:hidden}.video-editor-preview-panel{display:flex;min-height:0;flex-direction:column;align-items:center;padding:12px}.video-editor-preview{position:relative;flex:1;max-width:100%;max-height:calc(100% - 58px);margin:auto;display:grid;place-items:center;background:#000;overflow:hidden}.video-editor-preview video{width:100%;height:100%;object-fit:contain}.video-editor-preview-empty{position:absolute;color:#666}.video-editor-preview-text{position:absolute;transform:translate(-50%,-50%);max-width:88%;font-weight:700;white-space:pre-wrap;text-align:center;text-shadow:0 2px 5px #000,0 0 2px #000;cursor:pointer}.video-editor-preview-panel footer{height:52px;width:100%;display:flex;align-items:center;gap:9px}.video-editor-preview-panel footer button,.video-editor-preview-panel select{height:34px;border:1px solid #3c3c3c;border-radius:8px;background:#242424;color:#ddd;padding:0 9px}.video-editor-preview-panel footer code{font-size:13px}.video-editor-play{margin:auto;font-size:20px}.video-editor-properties{padding:22px;overflow:auto}.video-editor-properties header{display:flex;align-items:center;gap:9px;margin-bottom:22px;font-size:18px}.video-editor-properties>label,.video-editor-property-pair label{display:grid;gap:8px;margin:14px 0;color:#aaa}.video-editor-properties input:not([type=range]),.video-editor-properties select,.video-editor-properties textarea{width:100%;box-sizing:border-box;border:1px solid #3d3d3d;border-radius:8px;background:#242424;color:#eee;padding:10px}.video-editor-properties input[type=range]{width:100%}.video-editor-properties label b{color:#ddd}.video-editor-property-pair{display:grid;grid-template-columns:1fr 1fr;gap:10px}.video-editor-danger{width:100%;margin-top:20px;border:1px solid #6a3535;border-radius:9px;background:#2f2020;color:#ff9393;padding:11px}.video-editor-properties-empty{height:100%;display:grid;place-content:center;justify-items:center;gap:12px;color:#777;text-align:center}.video-editor-properties-empty .el-icon{font-size:50px}.video-editor-properties-empty strong{color:#eee;font-size:20px}.video-editor-timeline{grid-column:3/5;min-width:0;display:grid;grid-template-rows:48px 52px 32px 1fr}.video-editor-timeline>header{display:flex;align-items:center;gap:10px;padding:0 14px;border-bottom:1px solid #303030}.video-editor-timeline>header strong{border-radius:7px;background:#3a3a3a;padding:8px 13px}.video-editor-timeline>header button{border:0;background:none;color:#aaa;font-size:20px}.video-editor-toolbar{display:flex;align-items:center;gap:4px;padding:0 14px;border-bottom:1px solid #303030}.video-editor-toolbar button{width:34px;height:34px;border:0;border-radius:7px;background:transparent;color:#aaa}.video-editor-toolbar button:hover,.video-editor-toolbar button.active{background:#343434;color:white}.video-editor-toolbar button:disabled{opacity:.3}.video-editor-toolbar i{height:28px;border-left:1px solid #383838;margin:0 6px}.video-editor-toolbar span{flex:1}.video-editor-toolbar input{width:130px}.video-editor-ruler{position:relative;margin-left:82px;overflow:hidden;border-bottom:1px solid #292929;cursor:pointer}.video-editor-ruler span{position:absolute;top:7px;color:#777;font-size:10px}.video-editor-track-area{position:relative;overflow:auto;padding-left:82px;width:var(--timeline-width);min-width:100%;background:repeating-linear-gradient(90deg,transparent 0,transparent 35px,rgba(255,255,255,.025) 36px)}.video-editor-track-label{position:sticky;z-index:5;left:0;margin-left:-82px;width:82px;height:54px;display:flex;align-items:center;gap:7px;padding-left:13px;box-sizing:border-box;background:#181818;color:#888}.video-editor-track-label.is-audio,.video-editor-track-label.is-text{margin-top:4px}.video-editor-track{position:absolute;left:82px;right:0;height:54px}.video-editor-video-track{top:0;display:flex;gap:2px}.video-editor-audio-track{top:58px}.video-editor-text-track{top:116px}.video-editor-track article{height:50px;box-sizing:border-box;border:1px solid #444;border-radius:6px;background:#273550;overflow:hidden;cursor:pointer}.video-editor-video-track article{position:relative;display:grid;grid-template-columns:45px 1fr;grid-template-rows:1fr 18px;min-width:54px}.video-editor-video-track video{grid-row:1/3;width:45px;height:100%;object-fit:cover}.video-editor-video-track strong,.video-editor-video-track small{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;padding:3px 6px;font-size:10px}.video-editor-track article.active{border-color:#f5f5f5;box-shadow:0 0 0 1px white}.video-editor-audio-track article,.video-editor-text-track article{position:absolute;display:flex;align-items:center;gap:7px;padding:0 9px;background:#283f35;color:#bce7cd}.video-editor-text-track article{background:#4b3d26;color:#ffe1a4}.video-editor-track article strong{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.video-editor-playhead{position:absolute;z-index:8;top:0;bottom:0;width:2px;background:#f5f5f5;pointer-events:none}.video-editor-playhead i{position:absolute;top:-5px;left:-5px;width:12px;height:12px;border-radius:50%;background:white}@media(max-width:1250px){.video-editor-workspace{grid-template-columns:82px 290px minmax(420px,1fr) 290px}.video-editor-nav button{font-size:10px}.video-editor-library{font-size:12px}}
.video-editor-workspace{grid-template-rows:minmax(260px,1fr) minmax(306px,42vh)}
.video-editor-nav{min-height:0;overflow-y:auto}
.video-editor-nav button{height:clamp(48px,6.8vh,66px);flex:0 0 clamp(48px,6.8vh,66px)}
.video-editor-audio-thumb audio{display:none}
.video-editor-workspace.is-library-collapsed{grid-template-columns:104px 0 minmax(480px,1fr) 340px}
.video-editor-shortcuts{display:grid;gap:8px;margin:0}.video-editor-shortcuts div{display:flex;align-items:center;justify-content:space-between;gap:14px;color:#999}.video-editor-shortcuts dd{margin:0;border:1px solid #444;border-radius:6px;background:#292929;color:#ddd;padding:3px 7px;font-size:11px}
.video-editor-properties fieldset{min-width:0;margin:0;padding:0;border:0}.video-editor-properties fieldset>label,.video-editor-property-pair label{display:grid;gap:8px;margin:14px 0;color:#aaa}.video-editor-properties fieldset:disabled{opacity:.52}.video-editor-locked-hint{margin:-8px 0 14px;border:1px solid #6a5730;border-radius:8px;background:#30291d;color:#e7c77c;padding:10px;font-size:12px}
.video-editor-ruler{margin-left:156px}.video-editor-track-area{padding-left:156px}.video-editor-track-label{margin-left:-156px;width:156px;gap:4px;padding:0 8px}.video-editor-track-label>span{margin-right:auto;font-size:11px}.video-editor-track-label button{flex:0 0 22px;width:22px;height:25px;display:grid;place-items:center;border:0;border-radius:5px;background:transparent;color:#7d7d7d;padding:0;font-size:11px;cursor:pointer}.video-editor-track-label button:hover,.video-editor-track-label button.active{background:#353535;color:#fff}.video-editor-track{left:156px}
@media(max-width:1400px){.video-editor-workspace{grid-template-columns:82px 290px minmax(420px,1fr) 290px}.video-editor-nav button{font-size:10px}.video-editor-library{font-size:12px}.video-editor-workspace.is-library-collapsed{grid-template-columns:82px 0 minmax(420px,1fr) 290px}}
.video-editor-preview-panel footer{gap:4px;min-width:0}.video-editor-preview-panel footer button,.video-editor-preview-panel select{flex:0 0 auto;padding:0 5px;font-size:11px}.video-editor-preview-panel footer code{font-size:11px;white-space:nowrap}.video-editor-play{margin-left:auto;margin-right:auto}
.video-editor-topbar{height:48px;min-height:48px;padding:0 12px}.video-editor-back{font-size:20px}.video-editor-back span{font-size:14px}.video-editor-export{height:30px;margin-left:auto;border-radius:9px;padding:0 16px;font-size:13px}
.video-editor-workspace{grid-template-columns:64px 180px minmax(0,1fr) 390px;grid-template-rows:minmax(270px,1fr) minmax(288px,46vh);gap:6px;padding:6px}.video-editor-workspace.is-library-collapsed{grid-template-columns:64px 0 minmax(0,1fr) 390px}.video-editor-library{grid-row:1}
.video-editor-nav{padding:6px 3px;border:0;border-radius:0}.video-editor-nav button,.video-editor-nav button{height:52px;flex:0 0 52px;border-radius:10px;font-size:10px}.video-editor-nav button .el-icon{font-size:20px}.video-editor-library>header{height:52px;padding:0 14px;font-size:15px}.video-editor-library-tools{grid-template-columns:1fr 64px 32px;gap:5px;padding:12px}.video-editor-library-tools button{min-width:0}.video-editor-import{height:96px;margin:0 12px 12px;width:calc(100% - 24px)}.video-editor-assets{padding:0 10px 14px}.video-editor-assets article{grid-template-columns:52px minmax(0,1fr) 24px;gap:6px}.video-editor-assets video,.video-editor-audio-thumb{width:52px;height:38px}.video-editor-assets article>button{width:24px;height:24px}
.video-editor-preview-panel{padding:8px}.video-editor-preview{transform-origin:center;transition:transform .16s ease}.video-editor-preview-panel footer{height:42px}.video-editor-preview-panel footer button,.video-editor-preview-panel select{height:28px;border-radius:6px}.video-editor-timecode{border:0!important;background:transparent!important;font-family:ui-monospace,SFMono-Regular,Menlo,monospace;color:#f5f5f5!important;padding:0!important}.video-editor-timecode-input{width:86px;height:24px;box-sizing:border-box;border:1px solid #777;border-radius:4px;background:#111;color:#fff;padding:0 4px;font:11px ui-monospace,SFMono-Regular,Menlo,monospace}.video-editor-preview-panel:fullscreen{background:#111;padding:24px}.video-editor-preview-panel:fullscreen .video-editor-preview{max-height:calc(100vh - 84px)}
.video-editor-preview-empty{display:grid;place-items:center;gap:8px;text-align:center}.video-editor-preview-empty>.el-icon{font-size:34px}.video-editor-preview-empty strong{color:#eee;font-size:15px}.video-editor-preview-empty small{color:#777}.video-editor-preview-empty>div{display:flex;gap:8px;margin-top:4px}.video-editor-preview-empty button{border:1px solid #444;border-radius:8px;background:#242424;color:#eee;padding:8px 12px;cursor:pointer}.video-editor-preview-empty button:first-child{background:#f2f2f2;color:#111}
.video-editor-properties{padding:18px}.video-editor-timeline{grid-column:2/5;grid-row:2;grid-template-rows:36px 40px 26px 1fr}.video-editor-timeline>header{padding:0 12px}.video-editor-timeline>header strong{padding:6px 10px;font-size:13px}.video-editor-toolbar{gap:2px;padding:0 12px}.video-editor-toolbar button{width:28px;height:28px}.video-editor-toolbar i{height:24px;margin:0 4px}.video-editor-toolbar input{width:118px}
.video-editor-ruler{margin-left:180px}.video-editor-ruler span{top:5px}.video-editor-ruler span.is-frame{color:#999}.video-editor-track-area{padding-left:180px}.video-editor-track-label{margin-left:-180px;width:180px}.video-editor-track{left:180px}.video-editor-marker{position:absolute;z-index:10;top:0;width:18px;height:22px;transform:translateX(-9px);border:0;background:transparent;color:#f0b75a;padding:0}.video-editor-marker::after{content:"";position:absolute;top:18px;bottom:-170px;left:8px;border-left:1px dashed #a87535}.video-editor-track article.linked{box-shadow:inset 0 -3px 0 #70b7ff}.video-editor-track article.linked::after{content:"↗";position:absolute;right:4px;bottom:2px;color:#9ed0ff;font-size:10px}
@media(max-width:1100px){.video-editor-workspace{grid-template-columns:58px 168px minmax(360px,1fr) 300px}.video-editor-workspace.is-library-collapsed{grid-template-columns:58px 0 minmax(360px,1fr) 300px}.video-editor-properties{padding:14px}}
.video-editor-source-info{display:flex;align-items:center;justify-content:space-between;margin:10px 0;border:1px solid #343434;border-radius:8px;background:#202020;color:#888;padding:10px}.video-editor-source-info strong{color:#eee;font:12px ui-monospace,SFMono-Regular,Menlo,monospace}
.video-editor-ruler{cursor:ew-resize;touch-action:none;user-select:none}.video-editor-ruler span{pointer-events:none}
.video-editor-clip-thumb{grid-row:1/3;display:grid;place-items:center;width:45px;height:100%;background:linear-gradient(145deg,#405477,#26344d);color:#bfd1f4;font-size:20px}
.video-editor-playhead{will-change:left}
</style>
