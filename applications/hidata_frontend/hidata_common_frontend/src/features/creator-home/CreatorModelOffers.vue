<template>
  <section v-if="visible" class="promotion-banner" aria-labelledby="promotion-title">
    <div class="banner-inner">
      <div class="banner-heading">
        <svg class="banner-symbol" viewBox="0 0 32 32" fill="none" aria-hidden="true"><path d="M16 2 20 12 30 16 20 20 16 30 12 20 2 16 12 12Z" fill="currentColor" /></svg>
        <h2 id="promotion-title">限时创作特惠</h2>
      </div>
      <div class="banner-offers">
        <p v-for="offer in modelOffers" :key="offer.id" class="banner-offer">
          <span class="banner-model">{{ offer.name }} <small>低至</small></span>
          <strong class="banner-price"><span>¥</span>{{ offer.salePrice }}<small>/{{ offer.unit }}</small></strong>
          <span class="banner-discount">{{ offer.discountLabel }}</span>
        </p>
      </div>
      <div class="banner-actions">
        <button type="button" class="banner-cta" :disabled="creating" :aria-busy="creating" @click="$emit('create')">{{ creating ? '正在创建…' : '立即创作' }} <svg viewBox="0 0 20 20" fill="none" aria-hidden="true"><path d="M4 10h12m-5-5 5 5-5 5" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" /></svg></button>
      </div>
      <button type="button" class="banner-close" aria-label="关闭限时优惠横幅" @click="visible = false"><svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" /></svg></button>
    </div>
  </section>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { modelOffers } from './model-offers'

defineProps<{ creating?: boolean }>()
defineEmits<{ create: [] }>()
const visible = ref(true)
</script>

<style scoped>
.promotion-banner {
  position: relative;
  z-index: 30;
  color: #673b3d;
  background: linear-gradient(105deg, #fbd6b9 0%, #f8d6c7 42%, #efd1da 72%, #dfc7e8 100%);
  border-bottom: 1px solid #b7788b30;
}
.banner-inner {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto 32px;
  align-items: center;
  gap: 24px;
  max-width: 1920px;
  min-height: 80px;
  margin: 0 auto;
  padding: 16px clamp(20px, 2.5vw, 48px);
}
.banner-heading { display: flex; align-items: center; gap: 8px; padding: 5px 13px 5px 9px; border: 1px solid #a6607748; border-radius: 999px; white-space: nowrap; }
.banner-symbol { width: 22px; height: 24px; color: #a55973; }
.banner-heading h2 { margin: 0; font-size: 14px; font-weight: 650; letter-spacing: .5px; }
.banner-offers { display: flex; align-items: center; justify-content: center; gap: clamp(20px, 3vw, 48px); }
.banner-offer { display: flex; align-items: baseline; gap: 9px; margin: 0; white-space: nowrap; }
.banner-model { font-size: 16px; font-weight: 600; }
.banner-model small { margin-left: 4px; font-size: 12px; font-weight: 400; }
.banner-price { color: #a14d68; font-size: 27px; font-weight: 700; letter-spacing: -.6px; line-height: 1.2; font-variant-numeric: tabular-nums; }
.banner-price > span { margin-right: 2px; font-size: 18px; font-weight: 600; }
.banner-price > small { margin-left: 3px; font-size: 12px; font-weight: 400; letter-spacing: 0; }
.banner-discount { align-self: center; padding: 4px 7px; border: 1px solid #a6607740; border-radius: 5px; background: #fff5; color: #92516a; font-size: 12px; font-weight: 600; line-height: 1.25; }
.banner-actions { display: flex; align-items: center; gap: 15px; }
.promotion-banner .banner-cta {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  min-height: 42px;
  padding: 10px 17px;
  border-radius: 10px;
  background: #ab5272;
  color: #fff;
  box-shadow: 0 3px 12px #8d173b12;
  font-size: 14px;
  font-weight: 650;
  white-space: nowrap;
  transition: background .15s, box-shadow .15s;
}
.banner-cta svg { width: 18px; height: 18px; }
.promotion-banner .banner-cta:hover { background: #964561; box-shadow: 0 4px 16px #8d173b30; }
.promotion-banner .banner-close { display: grid; place-items: center; width: 32px; height: 36px; border-radius: 8px; color: #75475c; }
.banner-close svg { width: 22px; height: 22px; }
.promotion-banner .banner-close:hover { background: #a6607714; }
.promotion-banner button:focus-visible { outline: 2px solid #6e354e; outline-offset: 4px; }
.promotion-banner .banner-cta:disabled { opacity: .7; cursor: wait; }
@media (max-width: 1280px) {
  .banner-inner { gap: 16px; }
  .banner-heading h2 { font-size: 15px; }
  .banner-symbol { width: 22px; }
  .banner-offers { gap: 22px; }
  .banner-offer { gap: 6px; }
  .banner-model { font-size: 14px; }
  .banner-price { color: #a14d68; font-size: 24px; }
  .banner-actions { gap: 10px; }
}
@media (max-width: 1100px) {
  .banner-inner { grid-template-columns: minmax(0, 1fr) auto 32px; gap: 12px 16px; padding-block: 14px; }
  .banner-heading { grid-column: 1; grid-row: 1; }
  .banner-actions { grid-column: 2; grid-row: 1; }
  .banner-close { grid-column: 3; grid-row: 1; }
  .banner-offers { grid-column: 1 / -1; grid-row: 2; justify-content: flex-start; gap: 40px; }
  .banner-symbol { height: 24px; }
}
@media (max-width: 600px) {
  .banner-inner { padding: 12px 16px 15px; grid-template-columns: minmax(0, 1fr) auto 28px; gap: 11px 10px; }
  .banner-heading { gap: 4px; }
  .banner-heading h2 { font-size: 13px; letter-spacing: 0; }
  .banner-symbol { width: 20px; height: 23px; }
  .banner-offers { display: grid; grid-template-columns: 1fr; gap: 10px; }
  .banner-offer { display: grid; grid-template-columns: minmax(0, 1fr) auto max-content; align-items: center; gap: 8px; }
  .banner-model { font-size: 14px; }
  .banner-model small { margin-left: 3px; font-size: 10px; }
  .banner-price { color: #a14d68; font-size: 23px; }
  .banner-price > span { font-size: 16px; }
  .banner-price > small { font-size: 11px; }
  .banner-discount { justify-self: end; font-size: 11px; }
  .banner-actions { gap: 8px; }
  .promotion-banner .banner-cta { min-height: 32px; padding: 7px 10px; gap: 4px; border-radius: 7px; font-size: 12px; }
  .banner-cta svg { width: 14px; height: 14px; }
  .promotion-banner .banner-close { width: 28px; height: 32px; }
  .banner-close svg { width: 20px; height: 20px; }
}
@media (max-width: 360px) {
  .banner-inner { padding-inline: 12px; gap: 10px 6px; }
  .banner-offer { gap: 6px; grid-template-columns: minmax(0, 1fr) auto max-content; }
  .banner-model { font-size: 12px; white-space: normal; }
  .banner-price { color: #a14d68; font-size: 21px; }
  .banner-discount { padding-inline: 5px; font-size: 10px; }
}
@media (prefers-reduced-motion: reduce) { .promotion-banner .banner-cta { transition: none; } }
</style>
