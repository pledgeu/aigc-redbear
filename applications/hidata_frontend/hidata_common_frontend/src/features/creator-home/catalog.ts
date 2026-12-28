import { canvasSkillMap } from '../canvas-integration/model/skills'
import { buildCanvasSkillToken } from '../canvas-integration/model/prompt-document'

const artwork = import.meta.glob([
  '../../shared/assets/images/creator-home/hidata-*.webp',
  '../../shared/assets/images/creator-home/hidata-*.png',
  '../../shared/assets/images/creator-home/inspiration.svg',
  '../../shared/assets/images/creator-home/canvas-front.webp',
  '../../shared/assets/images/creator-home/quick-*.webp',
  '../../shared/assets/images/creator-home/quick-*.svg'
], { eager: true, query: '?url', import: 'default' }) as Record<string, string>
export const homeArtwork = (name: string) => artwork[`../../shared/assets/images/creator-home/${name}`] || ''

export type HomeSkill = {
  id: string
  title: string
  image: string
  category: string
  description: string
  target: '/canvas'
  requiresReference: boolean
  starter: string
}

// IDs are the actual Canvas skill IDs; runtime instructions stay in its catalog.
export const featuredSkills: HomeSkill[] = [
  { id: 'cinematic-texture', title: '电影质感生成', image: 'hidata-skill-cinematic-v1.webp', category: '质感调节', description: '按故事题材匹配光影、色彩与情绪，让一张图拥有电影叙事感。', target: '/canvas', requiresReference: false, starter: '描述你想拍摄的场景、人物与情绪：' },
  { id: 'super-storyboard', title: '超级故事板', image: 'hidata-skill-storyboard-v1.webp', category: '分镜叙事', description: '把故事展开为连续镜头，兼顾景别变化、角色造型与动作承接。', target: '/canvas', requiresReference: false, starter: '补充故事内容、角色设定与关键情节，可添加参考图：' },
  { id: 'character-three-view', title: '角色三视图', image: 'hidata-skill-character-v1.webp', category: '角色设定', description: '正面、侧面、背面统一呈现，把人物外观变成可复用的角色设定。', target: '/canvas', requiresReference: true, starter: '添加角色参考图，补充需要保留的服装、配饰与人物特征：' },
  { id: 'multi-camera-nine-grid', title: '多机位九宫格', image: 'hidata-skill-camera-v1.webp', category: '空间与机位', description: '围绕同一角色与场景，探索九种专业机位和镜头构图。', target: '/canvas', requiresReference: true, starter: '添加参考画面，补充希望强调的角色、场景与机位变化：' },
  { id: 'product-mockup', title: '产品 Mockup', image: 'hidata-skill-mockup-v1.webp', category: '商业设计', description: '让平面设计落在真实载体上，呈现包装、材质与商业展示效果。', target: '/canvas', requiresReference: true, starter: '添加设计或商品参考图，说明希望应用到的包装、载体与材质：' },
  { id: 'portrait-texture', title: '人像质感调节', image: 'hidata-skill-portrait-v1.webp', category: '质感调节', description: '保留人物身份，细调肤色、皮肤纹理和环境光，让人像更自然。', target: '/canvas', requiresReference: true, starter: '添加人像参考图，补充肤质、光线与人景融合的调整目标：' },
  { id: 'outpaint', title: '智能扩图', image: 'hidata-skill-outpaint-v1.webp', category: '画面延展', description: '从原有画面向外延展，让透视、光影与场景细节自然衔接。', target: '/canvas', requiresReference: true, starter: '添加原图，说明需要扩展的方向、目标画幅与环境细节：' },
  { id: 'product-sheet', title: '产品设定图', image: 'hidata-skill-product-reference-v1.png', category: '产品设定', description: '多视角展示商品结构、材质与工艺，为后续商业创作建立参考。', target: '/canvas', requiresReference: true, starter: '添加产品参考图，补充希望展示的视角、结构与材质细节：' }
]

export function homeSkillPrompt(skill: HomeSkill) {
  const definition = canvasSkillMap.get(skill.id)
  if (!definition) throw new Error(`未知的画布技能：${skill.id}`)
  return `${buildCanvasSkillToken(definition)}\n${skill.starter}`
}

export type HomeCampaign = {
  id: string
  title: string
  description: string
  image: string
  tone: 'green' | 'violet' | 'blue' | 'plum' | 'wine'
  eyebrow: string
  headline: [string, string]
  tagline: string
  details: string[]
  target: string
  actionLabel: string
  skillId?: string
}

export const homeCampaigns: HomeCampaign[] = [
  { id: 'canvas', title: '万能画布，把灵感连成作品', description: '自由连接文本、图片、视频与音频，组织你的创作流程。', image: 'hidata-banner-canvas-v1.webp', tone: 'violet', eyebrow: 'CREATIVE CANVAS', headline: ['灵感相连', '创作无界'], tagline: '一个画布，多种可能', details: ['在同一张画布中编排文本、图片、视频和音频节点。', '连接参考素材与生成节点，持续迭代提示词和画面。', '通过资产管理、历史版本与时间线继续完善作品。'], target: '/canvas', actionLabel: '新建创作画布' },
  { id: 'cinema', title: '电影质感，让每一帧更有戏', description: '按题材匹配光影、色彩与情绪，打磨画面的真实质感。', image: 'hidata-banner-cinema-v1.webp', tone: 'blue', eyebrow: 'CINEMATIC TEXTURE', headline: ['每一帧', '皆有戏'], tagline: '用光影讲好一个故事', details: ['从文字场景开始，也可以添加图片作为视觉底稿。', '选择电影风格、叙事情绪与胶片颗粒。', '保持主体与构图约束，让光线和材质服务故事表达。'], target: '/canvas', actionLabel: '使用电影质感生成', skillId: 'cinematic-texture' },
  { id: 'storyboard', title: '连贯分镜，让故事先被看见', description: '从故事板到九宫格、25 宫格，展开镜头与叙事节奏。', image: 'hidata-banner-storyboard-v1.webp', tone: 'plum', eyebrow: 'VISUAL STORYTELLING', headline: ['一段故事', '无限镜头'], tagline: '先看见，再创作', details: ['通过超级故事板呈现起因、发展、转折与结果。', '画布还提供九宫格、25 宫格和人物调度等分镜技能。', '结合角色参考图，描述连续动作、景别与光线关系。'], target: '/canvas', actionLabel: '使用超级故事板', skillId: 'super-storyboard' },
  { id: 'library', title: '项目与素材，随时回到创作现场', description: '整理参考素材与生成结果，让每一次创作都有迹可循。', image: 'hidata-banner-library-v1.webp', tone: 'wine', eyebrow: 'PROJECTS & ASSETS', headline: ['创作有序', '灵感常在'], tagline: '好素材，继续用起来', details: ['从项目列表打开已保存的画布，继续上一次创作。', '在画布资产管理中查看上传素材与生成结果。', '复用已有参考内容，调整节点并探索新的创作方向。'], target: '/projects', actionLabel: '查看我的项目' }
]
