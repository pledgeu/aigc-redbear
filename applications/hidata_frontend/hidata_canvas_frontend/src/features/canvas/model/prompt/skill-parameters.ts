/** Skill parameter defaults and execution text; no editor or persistence dependencies. */
import type { CanvasNode } from '../../../../entities/canvas/model/types'
import type { CanvasSkillDefinition } from '../skills'

export const getSkillParameterSelections = (node: CanvasNode, skill: CanvasSkillDefinition) =>
  (skill.parameters || []).map((parameter) => {
    const configuredValue = String(node.config.skillParameters?.[skill.id]?.[parameter.id] || '')
    const option = parameter.options.find((item) => item.value === configuredValue)
      || parameter.options.find((item) => item.value === parameter.defaultValue)
      || parameter.options[0]
    return {
      id: parameter.id,
      label: parameter.label,
      value: option?.value || '',
      optionLabel: option?.label || '',
      prompt: option?.prompt || ''
    }
  })

export const initializeSkillParameterDefaults = (node: CanvasNode, skill: CanvasSkillDefinition) => {
  if (!skill.parameters?.length) return
  const existing = node.config.skillParameters && typeof node.config.skillParameters === 'object'
    ? node.config.skillParameters
    : {}
  node.config.skillParameters = {
    ...existing,
    [skill.id]: {
      ...(existing[skill.id] || {}),
      ...Object.fromEntries(skill.parameters.map((parameter) => [
        parameter.id,
        existing[skill.id]?.[parameter.id] || parameter.defaultValue
      ]))
    }
  }
}

export const removeSkillParameterConfig = (node: CanvasNode, skillId: string) => {
  const existing = node.config.skillParameters
  if (!existing || typeof existing !== 'object' || !(skillId in existing)) return
  const next = { ...existing }
  delete next[skillId]
  node.config.skillParameters = next
}

export const getSkillExecutionPrompt = (node: CanvasNode, skill: CanvasSkillDefinition) => {
  const selections = getSkillParameterSelections(node, skill)
  const supplemental = node.data?.skillExecutionSupplement
  const supplementalPrompt = supplemental?.skillId === skill.id
    ? String(supplemental.prompt || '').trim()
    : ''
  if (!selections.length) {
    return [skill.prompt, supplementalPrompt].filter(Boolean).join('\n')
  }
  const parameterSummary = selections.map((item) => `${item.label}：${item.optionLabel}`).join('；')
  const parameterPrompts = selections.map((item) => item.prompt).filter(Boolean).join('\n')
  return [
    skill.prompt,
    `【参数选择】${parameterSummary}${parameterPrompts ? `\n${parameterPrompts}` : ''}`,
    supplementalPrompt
  ].filter(Boolean).join('\n')
}

export const composeSkillExecutionPrompt = (
  node: CanvasNode,
  userPrompt: string,
  skills: CanvasSkillDefinition[]
) => {
  if (!skills.length) return userPrompt
  const skillInstructions = skills.map((skill, index) =>
    `【内置 Skill ${index + 1}：${skill.label}】\n${getSkillExecutionPrompt(node, skill)}`
  ).join('\n\n')
  const userInstruction = userPrompt || '请基于已提供的参考素材执行上述 Skill，保持主体与视觉风格一致。'
  return `${skillInstructions}\n\n【用户输入】\n${userInstruction}`
}
