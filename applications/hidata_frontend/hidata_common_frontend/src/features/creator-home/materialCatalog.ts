import { homeArtwork } from './catalog'

const images = import.meta.glob([
  '../../shared/assets/images/editorial/*-expanded.jpg',
  '../../shared/assets/images/home/template-travel.png',
], { eager: true, query: '?url', import: 'default' }) as Record<string, string>
const image = (folder: string, name: string) => images[`../../shared/assets/images/${folder}/${name}`]!

export type MaterialCollection = 'canvas' | 'video'
export type HomeMaterial = {
  id: string
  title: string
  image: string
  collection: MaterialCollection
  category: string
  tags: string[]
  format: 'portrait' | 'square' | 'landscape'
  description: string
  prompt: string
  mediaType?: 'image' | 'video'
  mediaUrl?: string
  duration?: number
  width?: number
  height?: number
  size?: number
  author?: string
  sourceIds?: number[]
  folder?: string
  featured?: boolean
  showcaseRank?: number
  project?: string
}

// Local editorial assets: keep previews, labels and starter prompts together.
// These are inspiration images, not published user works or playable videos.
export const homeMaterials: HomeMaterial[] = [
  { id: 'burgundy', title: '酒红绮想 · 时装肖像', image: image('editorial', 'model-burgundy-expanded.jpg'), collection: 'canvas', category: '服装鞋包', tags: ['时装', '人像', '棚拍'], format: 'portrait', description: '用克制的背景和柔和侧光，突出酒红礼服的面料与人物轮廓。', prompt: '创作一张高端时装肖像：成年女性身穿酒红色礼服，回眸姿态，暖灰色影棚背景，柔和侧光，细腻织物质感，杂志摄影构图。' },
  { id: 'mockup', title: '植萃护肤 · 包装陈列', image: homeArtwork('hidata-skill-mockup-v1.webp'), collection: 'canvas', category: '美妆护理', tags: ['包装', '静物', '产品摄影'], format: 'square', description: '琥珀色瓶身与天然石材搭配，让产品陈列呈现安静的高级感。', prompt: '设计护肤品商业静物摄影，琥珀色玻璃瓶、米白纸盒与天然石材展台，深绿色背景，侧面自然光，细腻玻璃反射与纸张纹理，简洁留白。' },
  { id: 'portrait', title: '午后微光 · 自然人像', image: homeArtwork('hidata-skill-portrait-v1.webp'), collection: 'canvas', category: '人像摄影', tags: ['自然光', '肤质', '特写'], format: 'square', description: '捕捉窗边柔和的自然光，保留真实的肤质与轻松的情绪。', prompt: '一张自然人像近景，成年女性坐在窗边，柔和的午后光穿过绿植，真实皮肤纹理，温暖肤色，浅景深，安静自然的表情，电影摄影。' },
  { id: 'landscape', title: '山谷来信 · 日落风景', image: homeArtwork('hidata-skill-outpaint-v1.webp'), collection: 'canvas', category: '场景设计', tags: ['山谷', '旅行', '自然'], format: 'landscape', description: '山脉、村落与河流形成层次丰富的远景，适合作为场景设计的起点。', prompt: '金色日落中的山谷小镇，远处层叠山脉，石桥跨越清澈河流，岸边绿树与古老建筑，广角全景，细致的远近层次，温暖而宁静。' },
  { id: 'bag', title: '日常随行 · 包袋大片', image: image('editorial', 'product-bag-expanded.jpg'), collection: 'canvas', category: '服装鞋包', tags: ['包袋', '商品', '材质'], format: 'square', description: '以干净的布景和精确的光影突出包袋结构，传达日常穿搭灵感。', prompt: '创作高端包袋商品摄影，突出皮革纹理、提手与金属细节，干净简约的背景，柔和定向光，精致构图，适用于品牌商品主图。' },
  { id: 'cinematic', title: '蓝调时刻 · 电影叙事', image: homeArtwork('hidata-skill-cinematic-v1.webp'), collection: 'video', category: '电影质感', tags: ['电影', '街景', '光影'], format: 'portrait', description: '冷暖光线交织的街道，用一个画面建立人物和故事的氛围。', prompt: '电影感故事画面：成年女性穿着棕色外套走在海边古老小镇的街道，蓝调黄昏与暖色路灯交织，石墙纹理，细腻胶片颗粒，富有叙事感。' },
  { id: 'character', title: '冒险序章 · 角色设定', image: homeArtwork('hidata-skill-character-v1.webp'), collection: 'canvas', category: '角色设计', tags: ['角色', '三视图', '动画'], format: 'landscape', description: '从服装、配饰到姿态，建立统一的角色视觉参考。', prompt: '设计一位成年女性冒险家角色，短棕发、橄榄绿外套、米白长裤、棕色靴子与围巾，同一角色的正面、侧面、背面三视图，统一比例和光线，干净米色背景。' },
  { id: 'suit', title: '都市剪影 · 通勤穿搭', image: image('editorial', 'model-suit-expanded.jpg'), collection: 'canvas', category: '服装鞋包', tags: ['通勤', '穿搭', '时装'], format: 'portrait', description: '利落的服装线条配合日常场景，呈现自然的都市穿搭。', prompt: '都市通勤时装摄影，成年女性穿着剪裁利落的西装，现代建筑背景，自然光，低饱和色调，全身构图，突出服装版型与面料。' },
  { id: 'storyboard', title: '云端钟楼 · 故事分镜', image: homeArtwork('hidata-skill-storyboard-v1.webp'), collection: 'video', category: '故事分镜', tags: ['分镜', '奇幻', '叙事'], format: 'square', description: '将一次奇幻探险拆解为连续镜头，探索场景、动作与景别的变化。', prompt: '为一位成年女性冒险家探索云端钟楼的故事设计六格分镜，包含远景建立、人物中景、机械细节、表情特写、望远镜与日落全景，保持角色服装与场景光线一致，温暖奇幻动画风格。' },
  { id: 'shoes', title: '轻盈步调 · 鞋履静物', image: image('editorial', 'product-shoes-expanded.jpg'), collection: 'canvas', category: '服装鞋包', tags: ['鞋履', '静物', '商品'], format: 'square', description: '围绕鞋履的轮廓和细节构图，呈现干净、有呼吸感的产品画面。', prompt: '鞋履品牌商品静物摄影，简洁布景，突出鞋型轮廓、鞋底和面料细节，柔和阴影，干净配色，精致商业摄影质感。' },
  { id: 'camera', title: '一幕九景 · 镜头语言', image: homeArtwork('hidata-skill-camera-v1.webp'), collection: 'video', category: '故事分镜', tags: ['九宫格', '机位', '电影'], format: 'landscape', description: '围绕同一人物与场景，观察不同景别和机位带来的叙事变化。', prompt: '创作九宫格电影分镜，同一位成年女性站在黄昏钟楼露台，包含正面、侧面、背面、远景、中景、特写、俯拍、仰拍与越肩镜头，保持人物身份、服装、环境和光线一致。' },
  { id: 'jacket', title: '轻装出发 · 服装展示', image: image('editorial', 'product-jacket-expanded.jpg'), collection: 'canvas', category: '服装鞋包', tags: ['外套', '产品', '穿搭'], format: 'portrait', description: '让服装成为画面主体，关注廓形、层次和可感知的面料质地。', prompt: '服装品牌外套产品展示，清晰呈现剪裁轮廓、口袋、拉链与面料质地，极简背景，均匀柔光，干净自然的商业摄影。' },
  { id: 'travel', title: '追光之旅 · 旅行叙事', image: image('home', 'template-travel.png'), collection: 'video', category: '旅行短片', tags: ['旅行', '日落', '短片'], format: 'landscape', description: '从日落风景出发，寻找旅行故事中的场景、色彩与镜头节奏。', prompt: '规划一支山间旅行短片的视觉故事板，金色日落、湖面倒影、背包旅人的背影，远景与细节交替，温暖自然的色彩，宁静的叙事节奏。' },
  { id: 'scarf', title: '柔软时光 · 秋冬配饰', image: image('editorial', 'model-scarf-expanded.jpg'), collection: 'canvas', category: '服装鞋包', tags: ['围巾', '秋冬', '人像'], format: 'square', description: '用柔软的织物和温暖的光线，记录秋冬穿搭的细节。', prompt: '秋冬围巾时装摄影，成年模特佩戴有细腻纹理的围巾，自然放松的姿态，温暖的日光，柔和低饱和背景，突出配饰的色彩与织物触感。' },
  { id: 'product-sheet', title: '多面呈现 · 产品设定', image: homeArtwork('hidata-skill-product-reference-v1.png'), collection: 'canvas', category: '商业设计', tags: ['产品', '多视图', '服装'], format: 'square', description: '将产品的不同视角排列在同一画面，作为后续商业创作的视觉参考。', prompt: '制作蓝色户外外套产品设定板，成年模特正面、侧面、背面展示，搭配拉链、袖口与面料细节特写，白色背景，统一光线和产品颜色，整齐排版。' },
  { id: 'profile', title: '静谧侧影 · 人像练习', image: image('editorial', 'model-profile-expanded.jpg'), collection: 'canvas', category: '人像摄影', tags: ['肖像', '侧影', '自然光'], format: 'portrait', description: '以人物侧影作为视觉中心，练习简洁构图与柔和光线。', prompt: '成年女性侧面肖像，简洁背景，柔和自然侧光，突出面部轮廓和真实皮肤质感，安静的情绪，克制的色彩，杂志摄影风格。' },
  { id: 'cinema-study', title: '光影之间 · 电影美学', image: homeArtwork('hidata-banner-cinema-v1.webp'), collection: 'video', category: '电影质感', tags: ['电影', '色彩', '氛围'], format: 'landscape', description: '让光线、色彩与空间共同服务故事，探索电影画面的情绪表达。', prompt: '设计一组具有电影叙事感的画面，强调人物与环境的空间关系，使用有层次的明暗、克制的色彩与细腻胶片颗粒，保持光源方向一致，以镜头构图传达故事情绪。' },
]

export const collectionLabels: Record<MaterialCollection, string> = { canvas: '画布精选', video: '视频创作' }
export function filterMaterials(items: HomeMaterial[], collection: string, category: string, query: string) {
  const terms = query.trim().toLocaleLowerCase().split(/\s+/).filter(Boolean)
  return items.filter(item => (collection === 'all' || item.collection === collection)
    && (category === '全部' || item.category === category)
    && terms.every(term => [item.title, item.category, item.description, collectionLabels[item.collection], ...item.tags].join(' ').toLocaleLowerCase().includes(term)))
}
