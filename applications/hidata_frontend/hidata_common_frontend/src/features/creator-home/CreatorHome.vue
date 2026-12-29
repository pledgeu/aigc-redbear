<template>
  <div class="creator-home" :data-theme="theme" @click="profileOpen = false">
    <div class="creator-backdrop" aria-hidden="true">
      <img :src="homeVideoPoster" alt="">
      <video v-if="showBackgroundVideo && !backgroundVideoFailed" :poster="homeVideoPoster" autoplay muted loop playsinline preload="metadata" @error="backgroundVideoFailed = true">
        <source :src="homeVideo" type="video/mp4">
      </video>
    </div>
    <CreatorModelOffers v-if="showModelOffers" :creating="creatingPromoCanvas" @create="createPromoCanvas" />
    <header class="creator-header" :class="{ 'is-scrolled': headerScrolled }">
      <nav class="creator-nav" aria-label="主导航">
        <button class="is-active" @click="goHome"><el-icon><House /></el-icon><span>首页</span></button>
        <button @click="navigate('/projects')"><el-icon><Folder /></el-icon><span>项目</span></button>
        <button @click="router.push('/models')"><el-icon><Grid /></el-icon><span>模型目录</span></button>
        <button @click="showSkills"><el-icon><MagicStick /></el-icon><span>技能</span></button>
        <button @click="showMaterials"><el-icon><Picture /></el-icon><span>案例</span></button>
        <i aria-hidden="true"></i>
        <button @click="newCanvas()"><el-icon><Brush /></el-icon><span>万能画布</span></button>
        <button v-if="user && showHiSpeed" @click="navigate('/hispeed/dashboard')"><el-icon><Connection /></el-icon><span>HiSpeed</span></button>
      </nav>
      <div class="creator-header-controls">
      <div class="creator-language-nav">
        <LanguageSwitcher />
      </div>
      <div class="creator-account">
        <button class="creator-icon-button creator-theme" :aria-label="theme === 'dark' ? '切换为浅色' : '切换为深色'" :title="theme === 'dark' ? '切换为浅色' : '切换为深色'" @click="toggleTheme"><el-icon><Sunny v-if="theme === 'dark'" /><Moon v-else /></el-icon></button>
        <template v-if="user">
          <button class="creator-icon-button creator-gift" aria-label="积分流水" @click="openPoints('transactions')"><el-icon><Present /></el-icon></button>
          <WorkspaceNotificationBell :user-id="user.id" :notices="notices" :theme="theme" @action="openAccount" />
          <div class="creator-profile" @click.stop>
            <div class="creator-account-pill">
              <button :aria-label="`查看积分详情，剩余 ${creditText} 积分`" :title="`${creditText} 积分`" @click="openPoints()"><el-icon><Lightning /></el-icon>{{ creditShortText }}</button>
              <template v-if="paymentsEnabled"><span class="creator-membership-divider" aria-hidden="true"></span><button class="creator-membership-entry" @click="openRecharge">{{ mockEnabled ? '会员中心' : '积分充值' }}</button></template>
              <button aria-label="打开账号菜单" aria-haspopup="menu" :aria-expanded="profileOpen" @click="profileOpen = !profileOpen"><el-icon><User /></el-icon><el-icon><ArrowDown /></el-icon></button>
            </div>
            <section v-if="profileOpen" class="creator-profile-menu" role="menu" aria-label="账号菜单">
              <div class="creator-profile-summary"><span class="creator-avatar">{{ initial }}</span><div><strong>{{ user.username || user.account }}</strong><small>ID: {{ user.id }} <button aria-label="复制用户 ID" @click="copyId"><el-icon><CopyDocument /></el-icon></button></small></div></div>
              <StorageQuotaCard :preview="mockEnabled" @upgrade="openMembership()" />
              <button role="menuitem" @click="openAccount"><el-icon><Setting /></el-icon>账号设置</button>
              <button role="menuitem" @click="openAccount"><el-icon><UserFilled /></el-icon>填写邀请码</button>
              <button v-if="paymentsEnabled" role="menuitem" @click="openRecharge"><el-icon><User /></el-icon>{{ mockEnabled ? '会员中心' : '积分充值' }}</button>
              <button v-if="paymentsEnabled && mockEnabled" role="menuitem" @click="navigate('/coupons')"><el-icon><Present /></el-icon>优惠券中心</button>
              <button role="menuitem" @click="navigate('/group')"><el-icon><UserFilled /></el-icon>群组管理</button>
              <button v-if="paymentsEnabled && mockEnabled" role="menuitem" @click="openMembership('team')"><el-icon><UserFilled /></el-icon>团队会员</button>
              <button role="menuitem" @click="showModal('referral', '邀请好友')"><el-icon><Present /></el-icon>邀请好友</button>
              <button role="menuitem" @click="showModal('contact', '联系我们')"><el-icon><Headset /></el-icon>联系我们</button>
              <button role="menuitem" @click="openInfo('更新日志', '创作首页支持深色和浅色主题。')"><el-icon><Document /></el-icon>更新日志</button>
              <button role="menuitem" @click="logout"><el-icon><SwitchButton /></el-icon>退出登录</button>
            </section>
          </div>
        </template>
        <button v-else class="creator-login" @click="login('/home')">注册 / 登录</button>
      </div>
      </div>
    </header>

    <main class="creator-main">
      <section class="creator-hero" aria-labelledby="creator-title">
        <h1 id="creator-title"><span class="creator-inspiration"><img :src="homeArtwork('inspiration.svg')" alt="灵感"><span class="creator-inspiration-label">灵感</span></span><strong>于此绽放</strong></h1>
        <div class="creator-hero-links">
          <button class="creator-hero-credit" @click="newCanvas()">创作工作台 <span>|</span> 让想象成为作品 <el-icon><ArrowRight /></el-icon></button>
          <button v-if="showModelOffers" class="creator-hero-credit" @click="openStickerLaunch">功能上新 <span>|</span> 制作 GIF 表情包 <el-icon><ArrowRight /></el-icon></button>
        </div>
      </section>

      <section class="creator-quick" aria-label="快速创作">
        <button class="creator-new-canvas" @click="newCanvas()">
          <span class="creator-canvas-art" aria-hidden="true">
            <img class="creator-canvas-front" :src="homeArtwork('canvas-front.webp')" alt="">
          </span><strong>新建画布</strong>
        </button>
        <button v-for="item in quickActions" :key="item.title" class="creator-quick-card" @click="runQuickAction(item)"><strong>{{ item.title }}</strong><img :src="item.image" alt=""></button>
      </section>

      <section v-if="user" class="creator-projects" aria-labelledby="projects-title">
        <header class="creator-section-heading"><h2 id="projects-title">最近项目</h2><button @click="navigate('/projects')">查看全部 <el-icon><ArrowRight /></el-icon></button></header>
        <div v-if="projects.length" class="creator-project-grid">
          <button v-for="project in projects" :key="project.id" class="creator-project-card" @pointerenter="canvasApi.prefetchCanvas(String(project.id))" @click="navigate(`/canvas/${encodeURIComponent(project.id)}`)">
            <span class="creator-project-cover"><img v-if="projectPreview(project)" :src="projectPreview(project)" alt="" loading="lazy"><el-icon v-else><Picture /></el-icon></span><span><strong>{{ project.title || '未命名项目' }}</strong><small>编辑于 {{ relativeTime(project.updated_at || project.update_time || project.created_at || project.create_time) }}</small></span>
          </button>
        </div>
        <p v-else class="creator-project-state" role="status">{{ projectsLoading ? '正在加载项目…' : projectError || '还没有项目，新建画布开始创作。' }} <button v-if="projectError" @click="loadProjects">重试</button></p>
      </section>

      <section ref="skillsSection" class="creator-skills" aria-labelledby="skills-title">
        <header class="creator-section-heading"><h2 id="skills-title">精选技能</h2><button @click="openSkillLibrary">查看全部 <el-icon><ArrowRight /></el-icon></button></header>
        <div class="creator-skill-grid"><button v-for="skill in featuredSkills" :key="skill.id" class="creator-skill" :aria-label="skill.title" @click="openSkill(skill)"><span class="creator-skill-cover"><img :src="homeArtwork(skill.image)" :class="{ 'is-product-reference': skill.id === 'product-sheet' }" alt="" width="1672" height="941" loading="lazy" decoding="async"><span><span>精选</span><span>{{ skill.category }}</span></span></span><strong>{{ skill.title }}</strong><small class="creator-skill-summary">{{ skill.description }}</small></button></div>
      </section>
      <CreatorMaterialLibrary ref="materialLibrary" />
    </main>

    <footer class="creator-footer">
      <div><button @click="showModal('contact', '联系我们')">联系我们</button><span>|</span><a href="/legal/terms.html" target="_blank" rel="noopener noreferrer">账号使用说明</a><span>|</span><a href="/legal/privacy.html" target="_blank" rel="noopener noreferrer">数据处理说明</a><span>|</span><button @click="openInfo('特别鸣谢', '感谢每一位创作者。首页展示配图为原创视觉设计，持续探索创作的更多可能。')">特别鸣谢</button></div>
      <span v-if="copyright">{{ copyright }}</span>
      <div v-if="icp || securityCode" class="creator-registration">
        <a v-if="icp" href="https://beian.miit.gov.cn/" target="_blank" rel="noopener noreferrer">{{ icp }}</a>
        <a v-if="securityCode" :href="`https://beian.mps.gov.cn/#/query/webSearch?code=${securityCode}`" target="_blank" rel="noopener noreferrer"><img :src="securityBadge" alt="公安备案">{{ securityFiling }}</a>
      </div>
    </footer>

    <dialog ref="dialog" class="creator-dialog" :aria-label="modalTitle" :class="{ 'creator-dialog-wide': modalKind === 'membership' || modalKind === 'skills', 'creator-dialog-membership': modalKind === 'membership', 'creator-dialog-points': modalKind === 'points', 'sticker-dialog': modalKind === 'gif' }" @close="closeModal" @cancel.prevent="closeModal" @click="closeOnBackdrop">
      <header v-if="modalKind !== 'gif'" class="creator-dialog-heading"><h2>{{ modalTitle }}</h2><button autofocus aria-label="关闭弹窗" @click="closeModal"><el-icon><Close /></el-icon></button></header>
      <section v-if="modalKind === 'gif'" class="creator-sticker-launch">
        <button class="sticker-close" type="button" autofocus aria-label="关闭弹窗" @click="closeModal"><el-icon><Close /></el-icon></button>
        <h2>功能上新 · <em>GIF 表情包</em></h2>
        <p class="sticker-intro">描述一个动作，或上传角色参考图，做一张会动的表情包。</p>
        <div class="sticker-banner">
          <div class="sticker-copy">
            <strong>制作<em>动图</em></strong>
            <p>使用支持 GIF 输出的模型<br>创作循环表情。</p>
          </div>
          <picture class="sticker-art">
            <source media="(prefers-reduced-motion: reduce)" :srcset="stickerCover">
            <img :src="stickerDemo" width="256" height="256" alt="小蓝团欢呼的循环表情包">
          </picture>
        </div>
        <button class="sticker-cta" type="button" @click="navigate('/canvas?new=1&tool=gif-sticker')">去画布做表情包 <el-icon><ArrowRight /></el-icon></button>
      </section>
      <template v-else-if="paymentsEnabled && mockEnabled && modalKind === 'membership'">
        <div class="creator-membership-user"><span class="creator-avatar">{{ initial }}</span><div class="creator-member-identity"><strong>{{ user?.username || user?.account || '创作者' }}</strong><button @click="openPoints()">剩余积分 <el-icon><Lightning /></el-icon>{{ creditText }} <span aria-hidden="true">›</span></button></div><div class="creator-member-actions"><button class="creator-outline-button" @click="navigate('/payment?tab=recharge&mode=point_recharge')">购买积分</button><button class="creator-outline-button" @click="navigate('/payment?tab=orders')">订单管理</button></div></div>
        <div class="creator-member-tabs" role="tablist" aria-label="会员类型"><button role="tab" :aria-selected="memberKind === 'personal'" :class="{ 'is-active': memberKind === 'personal' }" @click="memberKind = 'personal'">个人会员</button><button role="tab" :aria-selected="memberKind === 'team'" :class="{ 'is-active': memberKind === 'team' }" @click="memberKind = 'team'">团队会员</button></div>
        <div v-if="periods.length" class="creator-period-tabs" aria-label="付费周期"><button v-for="period in periods" :key="period" :aria-pressed="memberPeriod === period" :class="{ 'is-active': memberPeriod === period }" @click="memberPeriod = period">{{ periodLabel(period) }}<small v-if="period > 1">分期发放</small></button></div>
        <p v-if="plansLoading" class="creator-modal-state" role="status">正在加载会员套餐…</p>
        <p v-else-if="plansError" class="creator-modal-state" role="alert">{{ plansError }} <button @click="loadPlans">重新加载</button></p>
        <div v-else class="creator-plan-grid">
          <article v-if="memberKind === 'personal'" class="creator-plan creator-plan-free"><div class="creator-plan-top"><h3>免费用户</h3><span>基础创作</span></div><p>从基础创作开始，按需充值积分</p><div class="creator-plan-price">免费</div><button disabled>免费基础权益</button><div class="creator-plan-points"><span>积分获取</span><strong>按需充值</strong></div><ul><li>5GB 云存储空间</li><li>使用画布规划创作</li><li>按需充值创作积分</li></ul></article>
          <article v-for="(plan, index) in visiblePlans" :key="plan.code" class="creator-plan" :class="`creator-plan-tier-${index % 3}`"><div class="creator-plan-top"><h3>{{ planTitle(plan) }}</h3><small v-if="planDiscount(plan, plans)" class="creator-plan-offer">{{ planDiscount(plan, plans)?.label }}</small></div><p>{{ planIntroduction(plan) }}</p><div class="creator-plan-price"><small>{{ plan.currency === 'CNY' ? '¥' : plan.currency }}</small>{{ Number(plan.price_amount).toLocaleString('zh-CN') }}<small>/ {{ periodLabel(planMonths(plan)).replace('付', '') }}</small></div><div class="creator-plan-average">{{ planMonths(plan) > 1 ? `折合约 ¥${(Number(plan.price_amount) / planMonths(plan)).toFixed(2)} / 月` : '权益有效期以套餐说明为准' }}</div><button @click="navigate(`/payment?tab=recharge&plan=${encodeURIComponent(plan.code)}`)">立即订阅 {{ planTitle(plan) }}</button><div class="creator-plan-points"><span>每期发放积分</span><strong><el-icon><Lightning /></el-icon>{{ plan.monthly_points.toLocaleString('zh-CN') }}</strong></div><div class="creator-plan-total">周期合计 {{ planTotalPoints(plan).toLocaleString('zh-CN') }} 积分</div><ul><li v-for="benefit in planBenefits(plan)" :key="benefit">{{ benefit }}</li></ul></article>
        </div>
        <div v-if="!plansLoading && !plansError && !visiblePlans.length" class="creator-member-empty" role="status"><span aria-hidden="true">✦</span><h3>暂无在售的{{ memberKind === 'team' ? '团队' : '个人' }}套餐</h3><p>可以先按需补充创作积分，或查看当前可选的个人会员计划。</p><div><button class="creator-primary-button" @click="navigate('/payment?tab=recharge&mode=point_recharge')">购买积分</button><button v-if="memberKind === 'team'" class="creator-outline-button" @click="memberKind = 'personal'">查看个人会员</button></div></div>
        <p v-if="visiblePlans.length" class="creator-member-footnote">套餐价格与发放权益以当前页面展示和结算页为准。会员积分按期发放，具体有效期见套餐说明。会员到期后存储额度恢复为 5GB，已有文件保留；超额时请升级或清理文件。</p>
      </template>
      <CreatorReferralPanel v-else-if="modalKind === 'referral' && user" :key="user.id" />
      <CreatorContactPanel v-else-if="modalKind === 'contact'" />
      <CreatorPointsPanel v-else-if="modalKind === 'points'" :key="pointsSession" :initial-tab="pointsTab" @navigate="navigate" />
      <template v-else-if="modalKind === 'skills'"><div class="creator-library-grid"><button v-for="skill in featuredSkills" :key="skill.title" @click="openSkill(skill)"><img :src="homeArtwork(skill.image)" alt=""><strong>{{ skill.title }}</strong><small>{{ skill.description }}</small></button></div></template>
      <template v-else-if="selectedSkill"><img class="creator-modal-image" :src="homeArtwork(selectedSkill.image)" :alt="selectedSkill.title"><p class="creator-modal-description">{{ selectedSkill.description }}</p><p class="creator-modal-note">{{ selectedSkill.requiresReference ? '先在画布中添加参考图，再补充你想要的效果并调整参数。' : '在画布中补充场景与创作要求，也可以添加参考图。' }}</p><button class="creator-primary-button" @click="startSkill(selectedSkill)">开始使用 <el-icon><ArrowRight /></el-icon></button></template>
      <CreatorAccountPanel v-else-if="modalKind === 'account' && user" :key="accountSession" @updated="user = $event" />
      <template v-else><p class="creator-modal-description">{{ modalDescription }}</p></template>
    </dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { workspaceUrl } from '../../shared/lib/workspace-navigation'
import { useRoute, useRouter } from 'vue-router'
import { ElIcon, ElMessage } from 'element-plus'
import { ArrowDown, ArrowRight, Brush, Close, Connection, CopyDocument, Document, Folder, Grid, Headset, House, Lightning, MagicStick, Moon, Picture, Present, Setting, Sunny, SwitchButton, User, UserFilled } from '@element-plus/icons-vue'
import WorkspaceNotificationBell from '@hidata/frontend-sdk/notification-bell'
import LanguageSwitcher from '@hidata/frontend-sdk/language-switcher'
import StorageQuotaCard from '@hidata/frontend-sdk/storage-quota-card'
import { mockEnabled } from '../../shared/config/runtime'
import { accountNotices } from '@hidata/frontend-sdk/notifications'
import { ensureAuthSession, fetchCurrentUser, getCachedUser, logoutAuthSession } from '../../shared/api/auth'
import { canvasApi } from '../canvas-integration/api/canvas-api'
import type { CanvasDocument } from '../../entities/canvas/model/types'
import { paymentRequest } from '@/entities/payment/payment-api'
import { paymentsEnabled } from '@hidata/frontend-sdk/environment'
import { planBenefits, planDiscount, planIntroduction, planMonths, planTitle, planTotalPoints, periodLabel, type PaymentPlan } from '@/entities/payment/membership-presentation'
import homeVideo from '../../shared/assets/videos/home-background.mp4'
import homeVideoPoster from '../../shared/assets/images/creator-home/home-video-poster.jpg'
import quickDirector from '../../shared/assets/images/creator-home/quick-director.svg'
import quickCharacter from '../../shared/assets/images/creator-home/quick-character.webp'
import quickElementReplacement from '../../shared/assets/images/creator-home/quick-element-replacement.svg'
import securityBadge from '../../shared/assets/images/editorial/public-security-badge.png'
import { featuredSkills, homeArtwork, homeSkillPrompt, type HomeSkill } from './catalog'
import CreatorModelOffers from './CreatorModelOffers.vue'
import CreatorMaterialLibrary from './CreatorMaterialLibrary.vue'
import CreatorReferralPanel from './CreatorReferralPanel.vue'
import CreatorContactPanel from './CreatorContactPanel.vue'
import CreatorPointsPanel from './CreatorPointsPanel.vue'
import CreatorAccountPanel from './CreatorAccountPanel.vue'
import './creator-home.css'
import { workspaceTheme, toggleWorkspaceTheme } from '../../shared/lib/workspace-theme'

import stickerDemo from './artwork/yay.gif'
import stickerCover from './artwork/yay-poster.png'

const copyright = import.meta.env.VITE_COPYRIGHT
const icp = import.meta.env.VITE_ICP_FILING
const securityFiling = import.meta.env.VITE_SECURITY_FILING
const securityCode = securityFiling?.match(/\d+/)?.[0]
const router = useRouter()
const route = useRoute()
const theme = workspaceTheme
const showModelOffers = import.meta.env.VITE_MODEL_OFFERS_ENABLED === 'true'
const showHiSpeed = import.meta.env.VITE_HISPEED_ENABLED === 'true'
const user = ref(getCachedUser())
const notices = computed(() => accountNotices(user.value))
const accountSession = ref(0)
const backgroundVideoFailed = ref(false)
const showBackgroundVideo = ref(false)
const headerScrolled = ref(false)
function updateHeaderScroll() { headerScrolled.value = window.scrollY > 8 }
const initial = computed(() => (user.value?.username || user.value?.account || 'H').slice(0, 1).toUpperCase())
const creditText = computed(() => user.value?.point == null ? '—' : Number(user.value.point).toLocaleString('zh-CN', { maximumFractionDigits: 2 }))
const creditShortText = computed(() => user.value?.point == null ? '—' : Number(user.value.point).toLocaleString('zh-CN', { notation: 'compact', maximumFractionDigits: 1 }))
const profileOpen = ref(false)
const skillsSection = ref<HTMLElement>()
const materialLibrary = ref<InstanceType<typeof CreatorMaterialLibrary>>()
type ProjectSummary = CanvasDocument & { id: string; preview_url?: string; preview_type?: string; cover_url?: string; updated_at?: string; created_at?: string; update_time?: string; create_time?: string }
const projects = ref<ProjectSummary[]>([])
const projectsLoading = ref(Boolean(user.value))
const projectError = ref('')
type QuickAction = {
  title: string
  image: string
  target?: '/canvas?new=1&tool=element-replacement' | '/canvas?new=1&tool=director-studio' | '/canvas?new=1&tool=character-studio'
  skillId?: 'character-three-view' | 'super-storyboard'
}
const quickActions: QuickAction[] = [
  { title: '3D 导演台', image: quickDirector, target: '/canvas?new=1&tool=director-studio' },
  { title: '角色造型室', image: quickCharacter, target: '/canvas?new=1&tool=character-studio' },
  { title: '超级故事板', image: homeArtwork('hidata-skill-storyboard-v1.webp'), skillId: 'super-storyboard' },
  { title: '元素替换', image: quickElementReplacement, target: '/canvas?new=1&tool=element-replacement' }
]

const dialog = ref<HTMLDialogElement>()
const modalKind = ref<'gif' | 'info' | 'account' | 'referral' | 'contact' | 'membership' | 'points' | 'skills' | 'skill'>('info')
const pointsTab = ref<'consumption' | 'transactions'>('consumption')
const pointsSession = ref(0)
const modalTitle = ref('')
const modalDescription = ref('')
const selectedSkill = ref<HomeSkill | null>(null)
const plans = ref<PaymentPlan[]>([])
const plansLoading = ref(false)
const plansError = ref('')
const memberKind = ref<'personal' | 'team'>('personal')
const memberPeriod = ref(12)
const categoryPlans = computed(() => plans.value.filter(plan => (plan.features?.membership_tier === 'team') === (memberKind.value === 'team')))
const periods = computed(() => [...new Set(categoryPlans.value.map(planMonths))].sort((a, b) => a - b))
const visiblePlans = computed(() => categoryPlans.value.filter(plan => planMonths(plan) === memberPeriod.value))
watch(periods, available => { if (available.length && !available.includes(memberPeriod.value)) memberPeriod.value = available.includes(12) ? 12 : available[0] || 1 })
let disposed = false

function toggleTheme() {
  toggleWorkspaceTheme()
}
function goHome() { profileOpen.value = false; window.scrollTo({ top: 0, behavior: 'smooth' }) }
function login(target: string) { closeModal(); void router.push({ path: '/login', query: { redirect: target } }) }
function navigate(target: string) {
  profileOpen.value = false
  closeModal()
  if (!user.value) { login(target); return }
  if (/^\/canvas(?:[/?#]|$)/.test(target)) window.location.assign(workspaceUrl(target))
  else void router.push(target)
}
const creatingPromoCanvas = ref(false)
async function createPromoCanvas() {
  if (creatingPromoCanvas.value) return
  if (!user.value) {
    window.location.assign(router.resolve({ path: '/login', query: { redirect: '/home?create=canvas' } }).href)
    return
  }
  creatingPromoCanvas.value = true
  try {
    const saved = await canvasApi.saveCanvas({ title: '未命名画布', nodes: [], edges: [] })
    if (!String(saved.id ?? '').trim()) throw new Error('画布尚未保存，请重试')
    navigate(`/canvas/${encodeURIComponent(String(saved.id))}`)
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : '创建画布失败，请重试')
  } finally { creatingPromoCanvas.value = false }
}
async function newCanvas(prompt?: string, type: 'image' | 'video' = 'image') {
  if (!user.value) { login('/canvas?new=1'); return }
  if (!prompt) { navigate(`/canvas?new=${Date.now()}`); return }
  try {
    const id = `node-${Date.now()}`;
    const saved = await canvasApi.saveCanvas({title:'技能创作',nodes:[{
      id,type,name:type === 'image' ? '图片创作' : '视频创作',x:80,y:80,
      inputPorts:['prompt','reference_images'],outputPorts:[type === 'image' ? 'image_url' : 'video_url'],
      inputs:{prompt},outputs:{},config:{},data:{promptDraft:prompt},status:'idle',
    }],edges:[],selected_node_id:id});
    if (saved.id == null) throw new Error('画布尚未保存，请重试');
    navigate(`/canvas/${encodeURIComponent(String(saved.id))}`);
  } catch (error) { ElMessage.error(error instanceof Error ? error.message : '创建画布失败'); }
}
function runQuickAction(item: (typeof quickActions)[number]) {
  if (item.skillId) {
    const skill = featuredSkills.find(candidate => candidate.id === item.skillId)
    if (skill) startSkill(skill)
    return
  }
  if (item.target) navigate(item.target)
}
function showSkills() { skillsSection.value?.scrollIntoView({ behavior: 'smooth', block: 'start' }) }
async function showModal(kind: typeof modalKind.value, title: string) {
  profileOpen.value = false; selectedSkill.value = null
  modalKind.value = kind; modalTitle.value = title; modalDescription.value = ''
  await nextTick()
  if (!dialog.value?.open) dialog.value?.showModal()
}
function openStickerLaunch() {
  void showModal('gif', '新功能：制作 GIF 表情包')
}
function announceStickersOnce() {
  const key = 'hidata:launch:gif-sticker-v2:' + (user.value?.id ?? 'guest')
  try {
    if (localStorage.getItem(key)) return
    localStorage.setItem(key, '1')
  } catch { return } // The home entry is available without local storage.
  openStickerLaunch()
}
function closeModal() {
  if (dialog.value?.open) dialog.value.close()
  if (modalKind.value === 'referral' || modalKind.value === 'contact') modalKind.value = 'info'
}
function closeOnBackdrop(event: MouseEvent) {
  if (event.target !== dialog.value) return
  const bounds = dialog.value.getBoundingClientRect()
  if (event.clientX < bounds.left || event.clientX > bounds.right || event.clientY < bounds.top || event.clientY > bounds.bottom) closeModal()
}
async function openInfo(title: string, description: string) { await showModal('info', title); modalDescription.value = description }
async function openAccount() { accountSession.value++; await showModal('account', '账号设置') }
async function openRequestedAccount() {
  if (route.query.panel !== 'account' || !user.value) return
  await openAccount()
  const query = { ...route.query }
  delete query.panel
  await router.replace({ query, hash: route.hash })
}
watch(() => route.query.panel, () => { void openRequestedAccount() })
async function openSkill(skill: HomeSkill) { await showModal('skill', skill.title); selectedSkill.value = skill }
function openSkillLibrary() { void showModal('skills', '全部技能') }
function startSkill(skill: HomeSkill) {
  if (!user.value) { login(`/home?skill=${encodeURIComponent(skill.id)}`); return }
  newCanvas(homeSkillPrompt(skill))
}
function showMaterials() { document.getElementById('materials')?.scrollIntoView({ behavior: 'smooth', block: 'start' }) }
function openRecharge() {
  if (mockEnabled) return openMembership()
  navigate('/payment?tab=recharge')
}
async function openMembership(kind: 'personal' | 'team' = 'personal') { memberKind.value = kind; await showModal('membership', '会员中心'); if (!plans.value.length) void loadPlans() }
async function openPoints(tab: 'consumption' | 'transactions' = 'consumption') {
  pointsTab.value = tab
  // Closing a native dialog preserves its children. Start a fresh panel on
  // every entry so the requested tab, page and account data are current.
  pointsSession.value += 1
  await showModal('points', '积分详情')
}
async function loadPlans() {
  if (!user.value) return
  plansLoading.value = true; plansError.value = ''
  try { plans.value = await paymentRequest<PaymentPlan[]>('/api/billing/plans'); if (periods.value.length && !periods.value.includes(memberPeriod.value)) memberPeriod.value = periods.value[0] || 1 }
  catch (error) { plansError.value = error instanceof Error ? error.message : '会员套餐加载失败' }
  finally { plansLoading.value = false }
}
async function loadProjects() {
  if (!user.value) return
  projectsLoading.value = true; projectError.value = ''
  try { const result = await canvasApi.listCanvases(4); if (!disposed) projects.value = result.filter(project => project.id != null).slice(0, 4).map(project => ({ ...project, id: String(project.id) })) }
  catch (error) { if (!disposed) projectError.value = error instanceof Error ? error.message : '项目加载失败' }
  finally { if (!disposed) projectsLoading.value = false }
}
function projectPreview(project: ProjectSummary) {
  const url = project.cover_url || project.preview_url || ''
  if (!url || ['music', 'audio'].includes(project.preview_type || '')) return ''
  if (url.includes('/api/upload/content/') && !/[?&]thumbnail=/.test(url)) return `${url}${url.includes('?') ? '&' : '?'}thumbnail=true`
  if (project.preview_type === 'video') return `/api/upload/thumbnail?url=${encodeURIComponent(url)}`
  return url
}
function relativeTime(value?: string) {
  const elapsed = Date.now() - new Date(value || '').getTime()
  if (!Number.isFinite(elapsed)) return '最近'
  if (elapsed < 60_000) return '刚刚'
  if (elapsed < 3_600_000) return `${Math.floor(elapsed / 60_000)} 分钟前`
  if (elapsed < 86_400_000) return `${Math.floor(elapsed / 3_600_000)} 小时前`
  return new Date(value!).toLocaleDateString('zh-CN')
}
async function copyId() { try { await navigator.clipboard.writeText(String(user.value?.id || '')); ElMessage.success('用户 ID 已复制') } catch { ElMessage.info(`用户 ID：${user.value?.id}`) } }
async function logout() {
  profileOpen.value = false
  try { await logoutAuthSession() } catch { ElMessage.info('本地登录状态已清除，服务暂时无法连接。') }
  finally { user.value = null; projects.value = []; plans.value = []; closeModal(); void router.replace('/') }
}
async function refreshPoints() { if (!user.value) return; try { const latest = await fetchCurrentUser({ force: true }); if (!disposed) user.value = latest } catch { if (!disposed) user.value = getCachedUser() } }
function handleEscape(event: KeyboardEvent) { if (event.key === 'Escape') profileOpen.value = false }
function handleSessionExpired() { user.value = null; projects.value = []; plans.value = []; profileOpen.value = false; closeModal() }
onMounted(async () => {
  document.title = '一站式 AI 视觉创作平台'
  const connection = (navigator as Navigator & { connection?: { saveData?: boolean } }).connection
  showBackgroundVideo.value = !connection?.saveData
    && !window.matchMedia('(prefers-reduced-motion: reduce)').matches
    && !window.matchMedia('(max-width: 767px)').matches
  updateHeaderScroll()
  window.addEventListener('scroll', updateHeaderScroll, { passive: true })
  if (route.hash === '#skills') window.requestAnimationFrame(showSkills)
  if (['#materials', '#cases'].includes(route.hash)) window.requestAnimationFrame(showMaterials)
  window.addEventListener('keydown', handleEscape)
  window.addEventListener('hidata:points-updated', refreshPoints)
  window.addEventListener('hidata:home-auth-expired', handleSessionExpired)
  if (user.value) { try { const verified = await ensureAuthSession({ silent: true }); if (disposed) return; user.value = verified; if (verified) void loadProjects() } catch { if (!disposed) user.value = null } }
  if (!disposed) {
    if (route.query.create === 'canvas' && user.value) {
      const query = { ...route.query }; delete query.create
      await router.replace({ path: route.path, query })
      await createPromoCanvas()
      return
    }
    if (route.query.panel === 'account') { await openRequestedAccount(); return }
    const requestedSkill = featuredSkills.find(skill => skill.id === route.query.skill)
    if (requestedSkill) void openSkill(requestedSkill)
    const requestedMaterial = route.query.case || route.query.material
    if (typeof requestedMaterial === 'string' && !requestedSkill) void materialLibrary.value?.openMaterialById(requestedMaterial)
    if (showModelOffers && !requestedSkill && !requestedMaterial && !route.hash && !dialog.value?.open) announceStickersOnce()
  }
})
onBeforeUnmount(() => { disposed = true; window.removeEventListener('scroll', updateHeaderScroll); window.removeEventListener('keydown', handleEscape); window.removeEventListener('hidata:points-updated', refreshPoints); window.removeEventListener('hidata:home-auth-expired', handleSessionExpired); closeModal() })
</script>

<style scoped>
.creator-hero-links { display:flex; flex-wrap:wrap; justify-content:center; column-gap:24px }

.sticker-dialog {
  width: min(850px, calc(100vw - 32px));
  padding: clamp(20px, 3vw, 34px);
  border-color: #ffffff1f;
  background: #28282a;
  color: #fff;
}
.sticker-dialog::backdrop { background: #07080bbd; backdrop-filter: blur(9px) }
.creator-sticker-launch { text-align: center }
.creator-sticker-launch h2 { margin: 0 36px; font-size: clamp(22px, 3vw, 32px); line-height: 1.35 }
.creator-sticker-launch em { color: #64e3c6; font-style: normal }
.sticker-intro { margin: 10px 0 24px; color: #d2d2d4; font-size: 15px; line-height: 1.6 }
button.sticker-close {
  position: absolute; right: 14px; top: 14px; width: 32px; height: 32px;
  display: grid; place-items: center; border-radius: 50%; background: #ffffff17; color: #eee;
}
.sticker-banner {
  position: relative; isolation: isolate; overflow: hidden;
  display: grid; grid-template-columns: 1.15fr 1fr; align-items: center;
  gap: 20px; padding: clamp(18px, 3vw, 36px) clamp(20px, 5vw, 64px);
  border: 1px solid #ffffff12; border-radius: 16px;
  background: radial-gradient(ellipse at 96% 110%, #25816f, transparent 55%), linear-gradient(125deg, #09111a 28%, #102635 66%, #123e46);
}
.sticker-banner::before {
  content: ''; position: absolute; inset: -55% -20% -55% 40%; z-index: -1;
  transform: rotate(-18deg); border-radius: 46%;
  border: 1px solid #62ebd444; box-shadow: 0 0 0 14px #69f2d610, 0 0 0 40px #58d5d214, 0 0 0 68px #55d9cd09;
}
.sticker-copy { text-align: left }
.sticker-copy strong { font-size: clamp(36px, 5.8vw, 72px); letter-spacing: -.06em; line-height: 1.1 }
.sticker-copy p { margin: 12px 0 0; color: #cef1ed; font-size: clamp(13px, 1.7vw, 19px); line-height: 1.6 }
.sticker-art { display: block; width: min(100%, 210px); justify-self: center; transform: rotate(3deg) }
.sticker-art img { display: block; width: 100%; height: auto; border-radius: 17%; box-shadow: 0 12px 24px #0005 }
button.sticker-cta {
  display: inline-flex; align-items: center; justify-content: center; gap: 12px;
  margin-top: 22px; padding: 0 30px; min-height: 46px; border-radius: 30px;
  background: linear-gradient(110deg, #55cef1, #55dea6); color: #092923; font-weight: 650;
}
button.sticker-cta:hover { filter: brightness(1.08) }
@media (max-width: 500px) {
  .sticker-dialog { padding: 22px 15px 18px }
  .sticker-intro { margin: 8px 10px 17px; font-size: 13px }
  .sticker-banner { padding: 24px 18px; gap: 12px }
  .sticker-art { max-width: 135px }
}
</style>
