import type { Ref } from 'vue'
import type { CanvasNode } from '../../../../entities/canvas/model/types'
import type { CanvasSkillDefinition } from '../skills'
import type { PromptCommandKind } from '../generation-catalog'

export type PromptMentionMenu = {
  visible: boolean
  query: string
  activeIndex: number
  atIndex: number
  cursor: number
  section: '' | Exclude<PromptCommandKind, '时间'>
}

export type PromptSelection = {
  selectedNodeId: Ref<string>
  selectedNode: Readonly<Ref<CanvasNode | undefined>>
  activeNodePrompt: Ref<string>
  promptCaretOffset: Ref<number>
}

export type PromptSkillCatalog = {
  canvasSkillMap: ReadonlyMap<string, CanvasSkillDefinition>
  ensureCanvasSkills: () => Promise<unknown>
}

export type PromptEditorPort = {
  promptEditorText: (editor?: HTMLElement | null) => string
  renderPromptEditor: () => void
  focusPromptEditor: (offset: number | (() => number)) => void
  handlePromptSelectionChange: () => void
}

export type PromptMenus = {
  promptModelMenuNodeId: Ref<string>
  promptParamPanelNodeId: Ref<string>
  promptSkillMenuNodeId: Ref<string>
  promptSkillSettings: Ref<{ nodeId: string; skillId: string }>
  selectedPromptSkillToken: Ref<string>
  promptMentionMenu: Ref<PromptMentionMenu>
}
