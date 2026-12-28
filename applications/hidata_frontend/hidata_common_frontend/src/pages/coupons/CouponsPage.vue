<template>
  <main class="coupon-center">
    <header><a href="/home">← 返回创作首页</a><h1>优惠券中心</h1><p>查看可用、已使用和已过期的优惠券。</p></header>
    <nav class="coupon-tabs" aria-label="优惠券状态"><button v-for="item in tabs" :key="item.key" :class="{ active: status === item.key }" @click="status = item.key">{{ item.label }} <span>{{ counts[item.key] ?? 0 }}</span></button></nav>
    <p v-if="loading" role="status">正在加载优惠券…</p><p v-else-if="error" role="alert">{{ error }} <button @click="load">重试</button></p>
    <section v-else class="coupon-grid"><article v-for="coupon in coupons" :key="coupon.id" class="coupon-card" :class="`is-${coupon.status}`"><div class="coupon-discount"><strong>¥{{ coupon.discount }}</strong><small>满 ¥{{ coupon.minimum }} 可用</small></div><div><h2>{{ coupon.status === 'available' ? '积分充值优惠券' : coupon.status === 'used' ? '已使用优惠券' : '已过期优惠券' }}</h2><p>有效期至 {{ date(coupon.expires_at) }}</p><small v-if="coupon.order_no">订单：{{ coupon.order_no }}</small></div></article><p v-if="!coupons.length" class="empty">暂无此类优惠券</p></section>
  </main>
</template>
<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
type Status = 'available' | 'used' | 'expired'
type Coupon = { id: number; discount: string; minimum: string; expires_at: string; status: Status; order_no?: string }
const tabs = [{ key: 'available', label: '可用' }, { key: 'used', label: '已使用' }, { key: 'expired', label: '已过期' }] as const
const status = ref<Status>('available'), coupons = ref<Coupon[]>([]), loading = ref(false), error = ref(''), counts = ref<Record<string, number>>({})
const date = (value: string) => new Date(value).toLocaleDateString('zh-CN', { timeZone: 'Asia/Shanghai' })
async function request(key: string) { const response = await fetch(`/api/referral/personal/coupons?status=${key}`, { credentials: 'include', cache: 'no-store' }); const payload = await response.json(); if (!response.ok || !payload.success) throw new Error(payload.message || '优惠券加载失败'); return payload.data.items as Coupon[] }
async function load() { loading.value = true; error.value = ''; try { coupons.value = await request(status.value); const all = await request('all'); counts.value = all.reduce((map, item) => { map[item.status] = (map[item.status] || 0) + 1; return map }, {} as Record<string, number>) } catch (e) { error.value = e instanceof Error ? e.message : '优惠券加载失败' } finally { loading.value = false } }
watch(status, load); onMounted(load)
</script>
<style scoped>
.coupon-center{max-width:960px;margin:auto;padding:40px 20px;line-height:1.6}.coupon-center header a{color:inherit}.coupon-tabs{display:flex;gap:8px;margin:28px 0}.coupon-tabs button{padding:10px 18px;border:1px solid #7775;border-radius:10px;background:transparent;color:inherit}.coupon-tabs button.active{background:#bda77d;color:#171717}.coupon-tabs span{margin-left:6px}.coupon-grid{display:grid;gap:14px}.coupon-card{display:flex;gap:20px;align-items:center;padding:20px;border:1px solid #7775;border-radius:16px}.coupon-discount{min-width:120px;color:#bda77d}.coupon-discount strong{display:block;font-size:32px}.coupon-discount small{display:block}.coupon-card h2{margin:0;font-size:17px}.coupon-card p{margin:6px 0;color:#999}.is-used,.is-expired{opacity:.65}.empty{text-align:center;color:#999}
</style>
