// HappyWan standard: official Beijing 480p output CNY 0.30/s × 0.8 = 0.24/s.
// Reference-video input is charged separately at the same resolution tier.
const campaignPrices = [
  {
    id: 'nano-banana-3',
    name: '香蕉3',
    resolution: '1K · 文生图',
    referenceName: 'WaveSpeed 原价',
    referenceUnits: 3600,
    saleUnits: 3300,
    priceNote: '1K 文生图',
    unit: '张',
  },
  {
    id: 'happywan',
    unit: '秒',
    name: 'HappyWan',
    resolution: '480p · 无参考视频',
    referenceName: '阿里百炼原价',
    referenceUnits: 3000,
    saleUnits: 2400,
    priceNote: '480p 无参考视频',
  },
] as const

const formatPrice = (units: number) => String(units / 10000)

export const modelOffers = campaignPrices.map((price) => {
  const discount = (price.saleUnits * 10) / price.referenceUnits
  const roundedDiscount = Math.round(discount * 100) / 100
  return {
    ...price,
    salePrice: formatPrice(price.saleUnits),
    referencePrice: formatPrice(price.referenceUnits),
    discountLabel: 'priceNote' in price ? price.priceNote : `${discount === roundedDiscount ? '' : '约 '}${roundedDiscount} 折`,
  }
})
