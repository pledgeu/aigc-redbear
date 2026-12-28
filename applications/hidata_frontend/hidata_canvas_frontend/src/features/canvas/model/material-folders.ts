export const materialFolders = ['参考素材', '场景', '分镜', '风格', '角色', '产品'] as const
export function inferMaterialFolder(kind: string, name: string, category = ''): string {
  if (kind === 'text') return '文档'
  if (kind === 'audio' || kind === 'music') return '音乐'
  const text = `${name} ${category}`
  if (/分镜|故事板|九宫格/.test(text)) return '分镜'
  if (/角色|人物|人像|三视图/.test(text)) return '角色'
  if (/产品|商品|珠宝|美妆|服装|家居日用|运动健身/.test(text)) return '产品'
  if (/场景|风光|建筑|室内|背景|空间/.test(text)) return '场景'
  if (/插画|风格|动漫|水墨/.test(text)) return '风格'
  return '参考素材'
}
