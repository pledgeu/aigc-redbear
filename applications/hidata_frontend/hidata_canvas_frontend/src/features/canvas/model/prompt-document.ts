import { compactCameraMotionPrompt } from './camera-motion'
import type {
  PromptCommandKind
} from './generation-catalog'

export type PromptMentionKind =
  | 'image'
  | 'audio'
  | 'video'

export type PromptMentionItem = {
  id: string
  nodeId: string
  kind: PromptMentionKind
  label: string
  url: string
  previewUrl?: string
  token: string
}

type PromptSkillView = {
  id: string
  label: string
  icon: string
  parameters?: unknown[]
}

type PromptRendererContext = {
  resolveMentionItem: (
    token: string
  ) => PromptMentionItem | null
  resolveSkill: (
    skillId: string
  ) => PromptSkillView | undefined
  selectedSkillToken: () => string
}

export const PROMPT_MENTION_PATTERN = (
  /@\{(参考图|参考音频|参考视频):([^|{}]+)\|([^{}]+)\}/g
)
export const PROMPT_COMMAND_PATTERN = (
  /@\{指令:(时间|镜头|运镜|速度):([^{}]+)\}/g
)
export const PROMPT_SKILL_PATTERN = (
  /@\{技能:([^|{}]+)\|([^{}]+)\}/g
)
export const PROMPT_TOKEN_PATTERN = /@\{[^{}]+\}/g

export const normalizePromptLayout = (
  value: unknown
) => {
  const prompt = compactCameraMotionPrompt(String(value || '')).replace(/\u200b/g, '')
  if (!prompt.trim()) return ''
  let hasSkill = false
  return prompt
    .replace(PROMPT_SKILL_PATTERN, (token) => {
      if (hasSkill) return ''
      hasSkill = true
      return token
    })
    .replace(/[ \t]{2,}/g, ' ')
    .replace(/^[ \t]*\n+(?=@\{技能:)/, '')
}

export const mentionKindText = (
  kind: PromptMentionKind
) => {
  if (kind === 'image') return '参考图'
  if (kind === 'audio') return '参考音频'
  return '参考视频'
}

export const safeMentionLabel = (value: string) => (
  String(value || '素材')
    .replace(/[{}|]/g, '')
    .trim()
    .slice(0, 48)
  || '素材'
)

export const buildMentionToken = (
  kind: PromptMentionKind,
  label: string,
  nodeId: string
) => (
  `@{${mentionKindText(kind)}:${safeMentionLabel(label)}|${nodeId}}`
)

/** Named references stay readable in the editor and in provider prompts. */
export const promptMentionText = (label: string) => (
  `@${safeMentionLabel(label).replace(/^@+/, '') || '素材'}`
)

/** A thumbnail click inserts a reference even without an @ trigger. */
export const insertPromptMentionToken = (
  prompt: string,
  token: string,
  start: number,
  cursor: number
) => {
  let from = Math.max(0, Math.min(start, prompt.length))
  const to = Math.max(from, Math.min(cursor, prompt.length))
  // The token already owns its @; consume a bare trigger before the caret.
  while (from > 0 && prompt[from - 1] === '@') from -= 1
  const after = prompt.slice(to)
  const separator = after && !/^[ \n\t]/.test(after) ? ' ' : ''
  return {
    prompt: `${prompt.slice(0, from)}${token}${separator}${after}`,
    cursor: from + token.length + separator.length
  }
}

export const buildPromptCommandToken = (
  kind: PromptCommandKind,
  label: string
) => (
  `@{指令:${kind}:${String(label || '')
    .replace(/[{}]/g, '')
    .trim()}}`
)

export const buildCanvasSkillToken = (
  skill: { id: string; label: string }
) => `@{技能:${skill.id}|${skill.label}}`

export const canvasPromptSkillIds = (
  prompt: string,
  isKnownSkill: (skillId: string) => boolean
) => Array.from(
  String(prompt || '').matchAll(PROMPT_SKILL_PATTERN)
)
  .map((match) => match[1])
  .filter(isKnownSkill)

export const parseMentionToken = (
  token: string,
  resolveSource: (
    nodeId: string
  ) => {
    type: string
    url: string
    previewUrl?: string
    label?: string
  } | undefined
): PromptMentionItem | null => {
  const match = token.match(
    /^@\{(参考图|参考音频|参考视频):([^|{}]+)\|([^{}]+)\}$/
  )
  if (!match) return null
  const kind: PromptMentionKind = match[1] === '参考音频'
    ? 'audio'
    : match[1] === '参考视频'
      ? 'video'
      : 'image'
  const nodeId = match[3]
  const source = resolveSource(nodeId)
  const url = source?.url || ''
  const label = safeMentionLabel(source?.label || match[2])
  return {
    id: `${nodeId}-${kind}`,
    nodeId,
    kind,
    label,
    url,
    previewUrl: (
      source?.type === 'image'
      || source?.type === 'video'
    ) ? (source?.previewUrl ?? (url.startsWith('asset://') ? '' : url)) : '',
    token: source?.label ? buildMentionToken(kind, label, nodeId) : token
  }
}

const escapeHtml = (value: string) => (
  String(value || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
)

export const createPromptDocumentRenderer = (
  context: PromptRendererContext
) => {
  const mentionTokenHtml = (token: string) => {
    const item = context.resolveMentionItem(token)
    if (!item) return escapeHtml(token)
    const media = item.kind === 'image' && item.previewUrl
      ? `<img src="${escapeHtml(item.previewUrl)}" alt="">`
      : (
        `<i class="canvas-prompt-mention__icon is-${item.kind}">`
        + `${item.kind === 'audio' ? '♪' : item.kind === 'video' ? '▶' : '▧'}`
        + '</i>'
      )
    return (
      `<span class="canvas-prompt-mention is-${item.kind}" `
      + `contenteditable="false" data-token="${escapeHtml(item.token)}">`
      + `${media}<b>${escapeHtml(promptMentionText(item.label))}</b>`
      + `<em>${escapeHtml(mentionKindText(item.kind))}</em></span>`
    )
  }

  const commandTokenHtml = (token: string) => {
    const match = token.match(
      /^@\{指令:(时间|镜头|运镜|速度):([^{}]+)\}$/
    )
    if (!match) return escapeHtml(token)
    const kind = match[1] as PromptCommandKind
    const icon = kind === '时间'
      ? '◷'
      : kind === '镜头'
        ? '▣'
        : kind === '运镜'
          ? '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M8 5l1.5-2h5L16 5h4v15H4V5z"/><circle cx="12" cy="12" r="4"/></svg>'
          : '◴'
    const className = kind === '时间'
      ? 'time'
      : kind === '镜头'
        ? 'shot'
        : kind === '运镜'
          ? 'motion'
          : 'speed'
    return (
      `<span class="canvas-prompt-command is-${className}" `
      + `contenteditable="false" data-token="${escapeHtml(token)}">`
      + `<i>${icon}</i><b>${escapeHtml(match[2])}</b></span>`
    )
  }

  const skillTokenHtml = (token: string) => {
    const match = token.match(
      /^@\{技能:([^|{}]+)\|([^{}]+)\}$/
    )
    if (!match) return escapeHtml(token)
    const skill = context.resolveSkill(match[1])
    if (!skill) return escapeHtml(token)
    const action = skill.parameters?.length
      ? (
        `<em class="canvas-prompt-skill__settings" `
        + `data-skill-settings="${escapeHtml(skill.id)}" `
        + 'title="调整 Skill 参数"></em>'
      )
      : (
        `<em class="canvas-prompt-skill__reopen" `
        + `data-skill-reopen="${escapeHtml(skill.id)}" `
        + 'title="打开 Skill 列表"></em>'
      )
    const selectedClass = (
      context.selectedSkillToken() === token
    ) ? ' is-selected' : ''
    const title = selectedClass
      ? '点击左侧 × 或按 Delete 删除'
      : '点击选中 Skill'
    return (
      `<span class="canvas-prompt-skill${selectedClass}" `
      + `contenteditable="false" data-token="${escapeHtml(token)}" `
      + `title="${title}"><i>${escapeHtml(skill.icon)}</i>`
      + `<b>${escapeHtml(skill.label)}</b>${action}</span>`
    )
  }

  const promptTokenHtml = (token: string) => {
    if (token.startsWith('@{技能:')) {
      return skillTokenHtml(token)
    }
    if (token.startsWith('@{指令:')) {
      return commandTokenHtml(token)
    }
    return mentionTokenHtml(token)
  }

  const renderTokens = (prompt: string, pattern: RegExp, render: (token: string) => string) => {
    let html = ''
    let lastIndex = 0
    const textHtml = (text: string) => escapeHtml(text).replace(/\n/g, '<br>')
    for (const match of prompt.matchAll(pattern)) {
      html += textHtml(prompt.slice(lastIndex, match.index)) + render(match[0])
      lastIndex = match.index + match[0].length
    }
    return html + textHtml(prompt.slice(lastIndex))
  }

  return {
    promptToEditorHtml: (prompt: string) => renderTokens(normalizePromptLayout(prompt), PROMPT_TOKEN_PATTERN, promptTokenHtml),
    mentionsToEditorHtml: (prompt: string, pattern: RegExp) => renderTokens(prompt, pattern, mentionTokenHtml)
  }
}

export const readPromptFromEditorNode = (
  root: Node | null | undefined
): string => {
  if (!root?.childNodes) return ''
  let value = ''
  Array.from(root.childNodes).forEach((child) => {
    if (child.nodeType === Node.TEXT_NODE) {
      value += child.textContent || ''
      return
    }
    if (!(child instanceof HTMLElement)) return
    if (
      child.matches(
        '.canvas-prompt-mention, '
        + '.canvas-prompt-command, '
        + '.canvas-prompt-skill'
      )
    ) {
      value += child.dataset.token || child.textContent || ''
      return
    }
    if (child.tagName === 'BR') {
      value += '\n'
      return
    }
    if (
      child.tagName === 'DIV'
      || child.tagName === 'P'
    ) {
      if (value && !value.endsWith('\n')) value += '\n'
      value += readPromptFromEditorNode(child)
      if (!value.endsWith('\n')) value += '\n'
      return
    }
    value += readPromptFromEditorNode(child)
  })
  return value
}

export const parseCanvasPrompt = <
  TSkill extends { id: string }
>(
  prompt: string,
  resolveSkill: (
    skillId: string
  ) => TSkill | undefined
) => {
  const mentions: Array<{
    label: string
    nodeId: string
    kind: PromptMentionKind
  }> = []
  const skills: TSkill[] = []
  const promptWithoutSkills = String(prompt || '').replace(
    PROMPT_SKILL_PATTERN,
    (_raw, skillId) => {
      const skill = resolveSkill(String(skillId))
      if (
        skill
        && !skills.some((item) => item.id === skill.id)
      ) {
        skills.push(skill)
      }
      return ''
    }
  )
  const promptWithAssets = promptWithoutSkills.replace(
    PROMPT_MENTION_PATTERN,
    (_raw, kindLabel, label, nodeId) => {
      const kind: PromptMentionKind = (
        kindLabel === '参考音频'
          ? 'audio'
          : kindLabel === '参考视频'
            ? 'video'
            : 'image'
      )
      const safeLabel = safeMentionLabel(label)
      mentions.push({
        label: safeLabel,
        nodeId: String(nodeId),
        kind
      })
      return promptMentionText(safeLabel)
    }
  )
  const cleanPrompt = promptWithAssets
    .replace(
      PROMPT_COMMAND_PATTERN,
      (_raw, kind, label) => (
        `【${kind === '时间' ? '时长' : kind}：`
        + `${String(label).trim()}】`
      )
    )
    .replace(/[ \t]{2,}/g, ' ')
    .replace(/\n{3,}/g, '\n\n')
    .trim()
  return {
    cleanPrompt,
    mentions,
    skills
  }
}
