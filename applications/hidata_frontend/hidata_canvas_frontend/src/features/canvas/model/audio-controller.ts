import { ref } from 'vue'

import type {
  CanvasNode
} from '../../../entities/canvas/model/types'

export type CanvasAudioState = {
  currentTime: number
  duration: number
  playing: boolean
  playbackRate: number
}

type CanvasAudioControllerOptions = {
  notify: (message: string) => void
  findAudioElement?: (
    nodeId: string
  ) => HTMLAudioElement | null
  listAudioElements?: () => HTMLAudioElement[]
}

const emptyAudioState = (): CanvasAudioState => ({
  currentTime: 0,
  duration: 0,
  playing: false,
  playbackRate: 1
})

const defaultListAudioElements = () => Array.from(
  document.querySelectorAll<HTMLAudioElement>(
    'audio[data-audio-node-id]'
  )
)

const defaultFindAudioElement = (
  nodeId: string
) => defaultListAudioElements().find(
  (audio) => audio.dataset.audioNodeId === nodeId
) || null

export const formatCanvasAudioTime = (
  value: number | undefined
) => {
  const total = Math.max(
    0,
    Math.floor(Number(value) || 0)
  )
  const minutes = Math.floor(total / 60)
    .toString()
    .padStart(2, '0')
  const seconds = (total % 60)
    .toString()
    .padStart(2, '0')
  return `${minutes}:${seconds}`
}

export const createCanvasAudioController = (
  options: CanvasAudioControllerOptions
) => {
  const audioNodeStates = ref<
    Record<string, CanvasAudioState>
  >({})
  const findAudioElement = (
    options.findAudioElement
    || defaultFindAudioElement
  )
  const listAudioElements = (
    options.listAudioElements
    || defaultListAudioElements
  )

  const getAudioNodeState = (
    node: CanvasNode
  ) => (
    audioNodeStates.value[node.id]
    || emptyAudioState()
  )

  const syncAudioNodeState = (
    node: CanvasNode,
    event: Event
  ) => {
    const audio = event.currentTarget as
      HTMLAudioElement | null
    if (!audio) return
    audioNodeStates.value = {
      ...audioNodeStates.value,
      [node.id]: {
        currentTime: Number.isFinite(
          audio.currentTime
        )
          ? audio.currentTime
          : 0,
        duration: Number.isFinite(
          audio.duration
        )
          ? audio.duration
          : 0,
        playing: !audio.paused && !audio.ended,
        playbackRate: audio.playbackRate || 1
      }
    }
  }

  const toggleAudioNode = async (
    node: CanvasNode
  ) => {
    const audio = findAudioElement(node.id)
    if (!audio) return
    if (audio.paused || audio.ended) {
      if (
        audio.ended
        || (
          Number.isFinite(audio.duration)
          && audio.currentTime
            >= audio.duration - 0.05
        )
      ) {
        audio.currentTime = 0
      }
      listAudioElements().forEach((item) => {
        if (item !== audio) item.pause()
      })
      try {
        await audio.play()
      } catch {
        options.notify(
          '音频暂时无法播放，请检查素材地址'
        )
      }
      return
    }
    audio.pause()
  }

  const seekAudioNode = (
    node: CanvasNode,
    event: MouseEvent
  ) => {
    const audio = findAudioElement(node.id)
    const target = event.currentTarget as
      HTMLElement | null
    if (
      !audio
      || !target
      || !Number.isFinite(audio.duration)
      || audio.duration <= 0
    ) return
    const rect = target.getBoundingClientRect()
    const ratio = Math.max(
      0,
      Math.min(
        1,
        (
          event.clientX - rect.left
        ) / Math.max(1, rect.width)
      )
    )
    audio.currentTime = ratio * audio.duration
    syncAudioNodeState(
      node,
      { currentTarget: audio } as unknown as Event
    )
  }

  const getAudioProgress = (
    node: CanvasNode
  ) => {
    const state = getAudioNodeState(node)
    return state.duration > 0
      ? Math.max(
          0,
          Math.min(
            100,
            (
              state.currentTime
              / state.duration
            ) * 100
          )
        )
      : 0
  }

  const getAudioPlaybackRate = (
    node: CanvasNode
  ) => getAudioNodeState(node).playbackRate || 1

  const cycleAudioPlaybackRate = (
    node: CanvasNode
  ) => {
    const audio = findAudioElement(node.id)
    if (!audio) return
    const rates = [1, 1.25, 1.5, 2]
    const index = rates.findIndex(
      (rate) => (
        Math.abs(
          rate - audio.playbackRate
        ) < 0.01
      )
    )
    audio.playbackRate = rates[
      (index + 1) % rates.length
    ]
    syncAudioNodeState(
      node,
      { currentTarget: audio } as unknown as Event
    )
  }

  return {
    getAudioNodeState,
    syncAudioNodeState,
    toggleAudioNode,
    seekAudioNode,
    getAudioProgress,
    getAudioPlaybackRate,
    cycleAudioPlaybackRate,
    formatAudioTime: formatCanvasAudioTime
  }
}
