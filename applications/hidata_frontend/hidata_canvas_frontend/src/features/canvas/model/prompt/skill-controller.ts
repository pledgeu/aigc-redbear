/** Skill selection, parameter menus and token interactions. */
import { nextTick, type Ref } from 'vue'
import type { CanvasNode } from '../../../../entities/canvas/model/types'
import type { CanvasSkillDefinition, CanvasSkillParameter } from '../skills'
import { buildCanvasSkillToken, canvasPromptSkillIds, normalizePromptLayout, PROMPT_SKILL_PATTERN } from '../prompt-document'
import { getSkillParameterSelections, initializeSkillParameterDefaults, removeSkillParameterConfig } from './skill-parameters'
import type { PromptEditorPort, PromptMenus, PromptSelection, PromptSkillCatalog } from './types'

type PromptSkillOptions = {
  selection: PromptSelection
  catalog: PromptSkillCatalog & { isCanvasSkillSupported: (skill: CanvasSkillDefinition, type: string) => boolean }
  menus: PromptMenus
  editor: PromptEditorPort
  nodes: Ref<CanvasNode[]>
  notify: (message: string) => void
  persistedNodePrompt: (node: CanvasNode) => string
  setNodePromptDraft: (node: CanvasNode, prompt: string) => void
  onSelectionChanged: (node: CanvasNode, prompt: string) => void
  onParametersChanged: (node: CanvasNode) => void
  commitMutation: () => void
}

export const createPromptSkillController = (options: PromptSkillOptions) => {
  const { selection, catalog, menus, editor, nodes, notify, persistedNodePrompt,
    setNodePromptDraft, onSelectionChanged, onParametersChanged, commitMutation } = options
  const { selectedNodeId, selectedNode, activeNodePrompt, promptCaretOffset } = selection
  const { canvasSkillMap, ensureCanvasSkills, isCanvasSkillSupported } = catalog
  const { promptModelMenuNodeId, promptParamPanelNodeId, promptSkillMenuNodeId,
    promptSkillSettings, selectedPromptSkillToken, promptMentionMenu } = menus
  const { promptEditorText, renderPromptEditor, focusPromptEditor, handlePromptSelectionChange } = editor

  const closePromptMenus = () => {
    const hadSelectedSkill = Boolean(selectedPromptSkillToken.value)
    promptModelMenuNodeId.value = ''
    promptParamPanelNodeId.value = ''
    promptSkillMenuNodeId.value = ''
    promptSkillSettings.value = { nodeId: '', skillId: '' }
    selectedPromptSkillToken.value = ''
    promptMentionMenu.value.visible = false
    promptMentionMenu.value.section = ''
    if (hadSelectedSkill) nextTick(renderPromptEditor)
  }

  const promptSkillIds = (prompt: string) =>
    canvasPromptSkillIds(
      prompt,
      (skillId) => canvasSkillMap.has(skillId)
    )

  const isPromptSkillSelected = (node: CanvasNode, skillId: string) =>
    promptSkillIds(selectedNodeId.value === node.id ? activeNodePrompt.value : persistedNodePrompt(node)).includes(skillId)

  const getSkillParameterValue = (node: CanvasNode, skillId: string, parameter: CanvasSkillParameter) => {
    const skill = canvasSkillMap.get(skillId)
    if (!skill) return parameter.defaultValue
    return getSkillParameterSelections(node, skill)
      .find((item) => item.id === parameter.id)?.value || parameter.defaultValue
  }

  const getPromptSkillSettingsDefinition = (node: CanvasNode) => {
    if (promptSkillSettings.value.nodeId !== node.id) return null
    const skill = canvasSkillMap.get(promptSkillSettings.value.skillId)
    return skill?.parameters?.length ? skill : null
  }

  const closePromptSkillSettings = () => {
    promptSkillSettings.value = { nodeId: '', skillId: '' }
  }

  const openPromptSkillSettings = (node: CanvasNode, skillId: string) => {
    const skill = canvasSkillMap.get(skillId)
    if (!skill?.parameters?.length || !isPromptSkillSelected(node, skillId)) return
    initializeSkillParameterDefaults(node, skill)
    promptModelMenuNodeId.value = ''
    promptParamPanelNodeId.value = ''
    promptSkillMenuNodeId.value = ''
    promptMentionMenu.value.visible = false
    promptSkillSettings.value = { nodeId: node.id, skillId }
  }

  const setPromptSkillParameter = (
    node: CanvasNode,
    skillId: string,
    parameterId: string,
    value: string
  ) => {
    const skill = canvasSkillMap.get(skillId)
    const parameter = skill?.parameters?.find((item) => item.id === parameterId)
    if (!skill || !parameter || !parameter.options.some((item) => item.value === value)) return
    initializeSkillParameterDefaults(node, skill)
    node.config.skillParameters = {
      ...node.config.skillParameters,
      [skillId]: {
        ...(node.config.skillParameters?.[skillId] || {}),
        [parameterId]: value
      }
    }
    onParametersChanged(node)
    commitMutation()
  }

  const togglePromptSkillMenu = async (nodeId: string) => {
    const node = nodes.value.find((item) => item.id === nodeId)
    if (!node || (node.type !== 'image' && node.type !== 'video')) {
      notify('当前节点暂不支持 Skill')
      return
    }
    try {
      await ensureCanvasSkills()
    } catch {
      notify('Skill 列表载入失败，请稍后重试')
      return
    }
    promptSkillMenuNodeId.value = promptSkillMenuNodeId.value === nodeId ? '' : nodeId
    if (promptSkillMenuNodeId.value) {
      promptModelMenuNodeId.value = ''
      promptParamPanelNodeId.value = ''
      promptSkillSettings.value = { nodeId: '', skillId: '' }
      promptMentionMenu.value.visible = false
    }
  }

  const selectPromptSkill = (node: CanvasNode, skillId: string) => {
    const skill = canvasSkillMap.get(skillId)
    if (!skill || !isCanvasSkillSupported(skill, node.type)) return
    const current = selectedNodeId.value === node.id ? promptEditorText() : persistedNodePrompt(node)
    const token = buildCanvasSkillToken(skill)
    const existingToken = new RegExp(`@\\{技能:${skill.id.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\|[^{}]+\\}`)
    const currentSkillIds = promptSkillIds(current)
    const currentSkill = currentSkillIds.length ? canvasSkillMap.get(currentSkillIds[0]) : null
    let nextPrompt = ''
    let nextCaret = 0
    if (existingToken.test(current)) {
      nextPrompt = normalizePromptLayout(current.replace(PROMPT_SKILL_PATTERN, '').trimStart())
      nextCaret = Math.min(promptCaretOffset.value, nextPrompt.length)
      selectedPromptSkillToken.value = ''
      node.config.skillParameters = {}
      if (promptSkillSettings.value.skillId === skill.id) closePromptSkillSettings()
    } else if (currentSkill) {
      const currentTokenMatch = current.match(PROMPT_SKILL_PATTERN)
      const currentToken = currentTokenMatch?.[0] || ''
      const currentTokenIndex = currentToken ? current.indexOf(currentToken) : 0
      let replaced = false
      nextPrompt = normalizePromptLayout(current.replace(PROMPT_SKILL_PATTERN, () => {
        if (replaced) return ''
        replaced = true
        return token
      }))
      nextCaret = Math.max(0, currentTokenIndex + token.length)
      selectedPromptSkillToken.value = ''
      node.config.skillParameters = {}
      initializeSkillParameterDefaults(node, skill)
    } else {
      const cursor = Math.max(0, Math.min(promptCaretOffset.value, current.length))
      const before = current.slice(0, cursor)
      const after = current.slice(cursor)
      const beforeSpace = before && !/[\s]$/.test(before) ? ' ' : ''
      const afterSpace = after && !/^[\s]/.test(after) ? ' ' : ''
      nextPrompt = `${before}${beforeSpace}${token}${afterSpace}${after}`
      nextCaret = before.length + beforeSpace.length + token.length + afterSpace.length
      initializeSkillParameterDefaults(node, skill)
    }
    setNodePromptDraft(node, nextPrompt)
    activeNodePrompt.value = nextPrompt
    onSelectionChanged(node, nextPrompt)
    promptCaretOffset.value = nextCaret
    promptSkillMenuNodeId.value = ''
    promptSkillSettings.value = { nodeId: '', skillId: '' }
    commitMutation()
    focusPromptEditor(nextCaret)
  }

  const removePromptSkillToken = (node: CanvasNode, token: string, skillMatch: RegExpMatchArray) => {
    const current = promptEditorText()
    const tokenIndex = current.indexOf(token)
    const nextPrompt = normalizePromptLayout(current
      .replace(token, '')
      .replace(/[ \t]{2,}/g, ' ')
      .replace(/^[ \t]+|[ \t]+$/g, ''))
    setNodePromptDraft(node, nextPrompt)
    activeNodePrompt.value = nextPrompt
    selectedPromptSkillToken.value = ''
    removeSkillParameterConfig(node, skillMatch[1])
    if (promptSkillSettings.value.skillId === skillMatch[1]) closePromptSkillSettings()
    promptCaretOffset.value = Math.max(0, Math.min(tokenIndex, nextPrompt.length))
    promptMentionMenu.value.visible = false
    commitMutation()
    focusPromptEditor(() => promptCaretOffset.value)
  }

  const handlePromptEditorClick = (event: MouseEvent) => {
    const target = event.target instanceof HTMLElement ? event.target : null
    const skillElement = target?.closest<HTMLElement>('.canvas-prompt-skill')
    if (!skillElement) {
      handlePromptSelectionChange()
      return
    }
    const token = skillElement.dataset.token || ''
    const skillMatch = token.match(/^@\{技能:([^|{}]+)\|([^{}]+)\}$/)
    const node = selectedNode.value
    if (!token || !skillMatch || !node) return
    event.preventDefault()
    event.stopPropagation()
    if (target?.closest('[data-skill-settings]')) {
      openPromptSkillSettings(node, skillMatch[1])
      return
    }
    if (target?.closest('[data-skill-reopen]')) {
      promptCaretOffset.value = Math.max(0, promptEditorText().indexOf(token) + token.length)
      promptSkillSettings.value = { nodeId: '', skillId: '' }
      promptModelMenuNodeId.value = ''
      promptParamPanelNodeId.value = ''
      promptSkillMenuNodeId.value = node.id
      return
    }
    const current = promptEditorText()
    const tokenIndex = current.indexOf(token)
    if (selectedPromptSkillToken.value === token && target?.matches('i')) {
      removePromptSkillToken(node, token, skillMatch)
      return
    }
    selectedPromptSkillToken.value = token
    promptCaretOffset.value = Math.max(0, tokenIndex + token.length)
    promptMentionMenu.value.visible = false
    focusPromptEditor(() => promptCaretOffset.value)
  }

  return {
    closePromptMenus, promptSkillIds, isPromptSkillSelected, getSkillParameterValue,
    getPromptSkillSettingsDefinition, closePromptSkillSettings, setPromptSkillParameter,
    togglePromptSkillMenu, selectPromptSkill, removePromptSkillToken, handlePromptEditorClick
  }
}
