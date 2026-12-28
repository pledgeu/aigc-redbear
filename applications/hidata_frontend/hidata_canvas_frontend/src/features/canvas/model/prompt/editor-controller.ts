/** Rich-editor DOM and caret ownership. Graph links and persistence stay with callers. */
import { nextTick, watch, type Ref } from 'vue'
import type { CanvasNode } from '../../../../entities/canvas/model/types'
import { findPromptEditor, readPromptSelectionOffset, placePromptCaret } from '../../lib/prompt-editor-dom'
import { createPromptDocumentRenderer, normalizePromptLayout, readPromptFromEditorNode, type PromptMentionItem } from '../prompt-document'
import type { PromptMentionMenu, PromptSelection, PromptSkillCatalog } from './types'

type PromptEditorOptions = {
  selection: PromptSelection
  catalog: PromptSkillCatalog
  promptEditorRef: Ref<HTMLElement | HTMLElement[] | null>
  promptMentionMenu: Ref<PromptMentionMenu>
  reviewReadOnly: boolean
  mentionItemFromToken: (token: string) => PromptMentionItem | null
  getSelectedSkillToken: () => string
  getMentionCandidateCount: () => number
  setNodePromptDraft: (node: CanvasNode, prompt: string) => void
}

export const createPromptEditorController = (options: PromptEditorOptions) => {
  const { selection, catalog, promptEditorRef, promptMentionMenu, reviewReadOnly,
    mentionItemFromToken, getSelectedSkillToken, getMentionCandidateCount, setNodePromptDraft } = options
  const { selectedNodeId, selectedNode, activeNodePrompt, promptCaretOffset } = selection
  const { canvasSkillMap, ensureCanvasSkills } = catalog
  let syncingPromptEditor = false

  const rememberPromptCaret = () => {
    const editor = getPromptEditor()
    const selection = window.getSelection()
    if (editor && selection?.anchorNode && editor.contains(selection.anchorNode)) {
      promptCaretOffset.value = editorSelectionOffset()
      return
    }
    promptCaretOffset.value = Math.max(0, Math.min(promptCaretOffset.value, activeNodePrompt.value.length))
  }

  const {
    promptToEditorHtml
  } = createPromptDocumentRenderer({
    resolveMentionItem: mentionItemFromToken,
    resolveSkill: (skillId) => canvasSkillMap.get(skillId),
    selectedSkillToken: () => (
      getSelectedSkillToken()
    )
  })

  const getPromptEditor = () => findPromptEditor(selectedNodeId.value, promptEditorRef.value)

  const editorSelectionOffset = () => readPromptSelectionOffset(
    getPromptEditor(), activeNodePrompt.value.length
  )

  const setEditorCaretByPromptOffset = (offset: number) => placePromptCaret(getPromptEditor(), offset)

  const promptEditorText = (editor = getPromptEditor()) => normalizePromptLayout(editor
    ? readPromptFromEditorNode(editor).replace(/\n{3,}/g, '\n\n')
    : activeNodePrompt.value)

  const renderPromptEditor = () => {
    const editor = getPromptEditor()
    if (!editor) return
    if (
      !canvasSkillMap.size
      && activeNodePrompt.value.includes('@{技能:')
    ) {
      void ensureCanvasSkills().then(renderPromptEditor).catch(() => undefined)
    }
    const nextHtml = promptToEditorHtml(activeNodePrompt.value)
    if (editor.innerHTML === nextHtml) return
    syncingPromptEditor = true
    editor.innerHTML = nextHtml
    syncingPromptEditor = false
  }

  // Generation temporarily unmounts the composer. Its prompt state may not
  // change when it returns, so populate each new editor before the user types.
  watch(() => [selectedNodeId.value, ...(Array.isArray(promptEditorRef.value)
    ? promptEditorRef.value : [promptEditorRef.value])], () => {
    void nextTick(renderPromptEditor)
  }, { flush: 'post' })

  const currentMentionTrigger = () => {
    if (!getPromptEditor()) return null
    const cursor = editorSelectionOffset()
    const before = promptEditorText().slice(0, cursor)
    // The trigger belongs to the caret, not to the preceding word. This keeps
    // @ references available after Chinese text, punctuation, and mentions.
    const match = before.match(/@([\u4e00-\u9fa5\w.-]*)$/)
    if (!match) return null
    const atIndex = before.length - match[0].length
    return { atIndex, cursor, query: match[1] || '' }
  }

  const refreshPromptMentionMenu = () => {
    const trigger = currentMentionTrigger()
    if (!trigger) {
      promptMentionMenu.value.visible = false
      return
    }
    promptMentionMenu.value = {
      visible: true,
      query: trigger.query,
      activeIndex: Math.min(promptMentionMenu.value.activeIndex, Math.max(getMentionCandidateCount() - 1, 0)),
      atIndex: trigger.atIndex,
      cursor: trigger.cursor,
      section: ''
    }
  }

  const handlePromptInput = (event?: Event) => {
    if (reviewReadOnly) return
    const eventEditor = event?.currentTarget instanceof HTMLElement ? event.currentTarget : getPromptEditor()
    if (!syncingPromptEditor) {
      const prompt = promptEditorText(eventEditor)
      activeNodePrompt.value = prompt
      const node = selectedNode.value
      if (node) setNodePromptDraft(node, prompt)
    }
    promptCaretOffset.value = editorSelectionOffset()
    nextTick(refreshPromptMentionMenu)
  }

  const handlePromptEditorFocus = (event: FocusEvent) => {
    const editor = event.currentTarget instanceof HTMLElement
      ? event.currentTarget
      : getPromptEditor()
    if (!editor) return
    // The rich editor owns its DOM while focused. A generation result may
    // have updated Vue state while the previous prompt was still mounted,
    // so reconcile before the first click/keystroke can read stale text
    // back into the selected node.
    if (promptEditorText(editor) === activeNodePrompt.value) return
    renderPromptEditor()
    promptCaretOffset.value = activeNodePrompt.value.length
    setEditorCaretByPromptOffset(promptCaretOffset.value)
  }

  // A click or caret movement changes only the selection. Re-writing the
  // prompt here can make Vue re-render the contenteditable node and reset the
  // browser's native caret position (most visibly when clicking mid-prompt).
  const handlePromptSelectionChange = () => {
    promptCaretOffset.value = editorSelectionOffset()
    nextTick(refreshPromptMentionMenu)
  }

  // Defer DOM reconciliation until Vue has applied the prompt state. A getter
  // preserves callers that intentionally use the latest caret at that time.
  const focusPromptEditor = (offset: number | (() => number)) => {
    void nextTick(() => {
      renderPromptEditor()
      getPromptEditor()?.focus()
      setEditorCaretByPromptOffset(typeof offset === 'function' ? offset() : offset)
    })
  }

  return {
    getPromptEditor, editorSelectionOffset, setEditorCaretByPromptOffset,
    promptEditorText, renderPromptEditor, focusPromptEditor, rememberPromptCaret,
    currentMentionTrigger, handlePromptInput, handlePromptEditorFocus,
    handlePromptSelectionChange
  }
}
