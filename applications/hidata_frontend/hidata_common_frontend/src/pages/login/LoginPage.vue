<template>
  <div class="login-page">
    <main class="login-shell" aria-labelledby="login-title">
      <section class="login-showcase" :style="{ backgroundImage: `url(${showcasePoster})` }" aria-label="创意作品展示">
        <video
          v-if="!videoFailed"
          ref="showcaseVideo"
          class="login-showcase-video"
          :poster="showcasePoster"
          :autoplay="!reducedMotion"
          muted loop playsinline :preload="reducedMotion ? 'none' : 'auto'"
          aria-hidden="true"
          @play="videoPlaying = true"
          @pause="videoPlaying = false"
          @error="videoFailed = true"
        ><source :src="showcaseVideoUrl" type="video/mp4" @error="videoFailed = true" /></video>
        <div class="login-showcase-shade" aria-hidden="true"></div>
        <div class="login-showcase-copy">
          <h1>让想象，<br />成为下一帧。</h1>
          <p class="login-showcase-description">从灵感到作品，开启你的创作。</p>
          <div class="login-showcase-footer">
            <span>创意放映室</span>
            <button v-if="!videoFailed" class="login-video-toggle" type="button" :aria-label="videoPlaying ? '暂停背景视频' : '播放背景视频'" @click="toggleVideoPlayback">
              <svg v-if="videoPlaying" viewBox="0 0 20 20" fill="currentColor" aria-hidden="true"><rect x="5" y="4" width="3" height="12" rx="1" /><rect x="12" y="4" width="3" height="12" rx="1" /></svg>
              <svg v-else viewBox="0 0 20 20" fill="currentColor" aria-hidden="true"><path d="M6 3.8a.8.8 0 0 1 1.2-.7l10 6.2a.8.8 0 0 1 0 1.4l-10 6.2a.8.8 0 0 1-1.2-.7z" /></svg>
            </button>
          </div>
        </div>
      </section>

      <section class="login-panel" :class="{ 'is-register': activeMode === 'register' }">
        <RouterLink class="login-close" to="/" aria-label="关闭登录，返回首页" title="返回首页">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><path d="m6 6 12 12M18 6 6 12" /></svg>
        </RouterLink>
        <div class="login-card">
          <div class="login-card-heading">
            <h2 id="login-title">{{ headingTitle }}</h2>
            <p v-if="privatePreview">内测期间仅限已开通的账号登录。</p>
            <p v-else>{{ activeMode === 'register' ? '用一个账号，连接你的创作灵感' : '欢迎来到你的 AI 创作空间' }}</p>
          </div>

          <div v-if="smsEnabled" class="login-tabs" aria-label="选择登录方式">
            <button :class="{ 'is-active': activeMode === 'phone' }" :aria-pressed="activeMode === 'phone'" :disabled="submitting || sendingCode" type="button" @click="switchMode('phone')">手机号登录</button>
            <button :class="{ 'is-active': activeMode !== 'phone' }" :aria-pressed="activeMode !== 'phone'" :disabled="submitting || sendingCode" type="button" @click="switchMode('login')">账号登录</button>
          </div>

          <div v-if="!privatePreview && (referralLoading || referralError || referralCompany || personalReferral)" class="login-referral" role="status">
            <template v-if="referralLoading">正在验证邀请码…</template>
            <template v-else-if="referralError">{{ referralError }}</template>
            <template v-else-if="personalReferral">好友邀请已确认。</template>
            <template v-else>邀请码已验证<br /><small>新注册账户将自动归属邀请方，已有账户登录不会改变归属。</small></template>
          </div>

          <form class="login-form" :aria-busy="submitting" @submit.prevent="activeMode === 'login' ? submitLogin() : activeMode === 'register' ? submitRegister() : submitPhoneLogin()">
            <template v-if="activeMode === 'phone'">
              <div class="login-input-wrap login-phone-field">
                <span class="login-country-code" aria-hidden="true">+86</span>
                <label class="login-sr-only" for="login-phone">中国大陆手机号</label>
                <input id="login-phone" :disabled="submitting || sendingCode" v-model.trim="phoneForm.phone" autocomplete="tel-national" inputmode="tel" maxlength="11" name="phone" placeholder="请输入手机号" type="tel" :aria-describedby="!smsEnabled ? 'phone-coming-soon' : undefined" />
              </div>
              <div class="login-input-wrap login-code-field">
                <label class="login-sr-only" for="login-sms-code">短信验证码</label>
                <input id="login-sms-code" :disabled="submitting || sendingCode" v-model.trim="phoneForm.code" autocomplete="one-time-code" inputmode="numeric" maxlength="6" name="sms-code" placeholder="请输入验证码" type="text" :aria-describedby="!smsEnabled ? 'phone-coming-soon' : undefined" />
                <button type="button" :disabled="!smsEnabled || smsLoading || sendingCode || submitting || smsCountdown > 0" @click="sendCode">{{ sendingCode ? '发送中…' : smsCountdown > 0 ? `${smsCountdown}s 后重发` : '获取验证码' }}</button>
              </div>
              <p v-if="!smsEnabled" id="phone-coming-soon" class="login-inline-notice" role="status"><span class="login-notice-dot" aria-hidden="true"></span>{{ smsLoading ? '正在确认短信服务状态…' : '手机号登录暂未开放，请先使用账号登录。' }}</p>
            </template>
            <template v-else-if="activeMode === 'login'">
              <label class="login-field">
                <span class="login-sr-only">账号</span>
                <input v-model.trim="loginForm.account" autocomplete="username" name="account" placeholder="请输入账号" type="text" :disabled="submitting || sendingCode" />
              </label>
              <div class="login-input-wrap login-password-field">
                <label class="login-sr-only" for="login-password">密码</label>
                <input id="login-password" v-model="loginForm.password" autocomplete="current-password" name="password" placeholder="请输入密码" :type="passwordVisible ? 'text' : 'password'" :disabled="submitting || sendingCode" />
                <button type="button" class="login-password-toggle" :aria-label="passwordVisible ? '隐藏密码' : '显示密码'" :aria-pressed="passwordVisible" @click="passwordVisible = !passwordVisible">
                  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z" /><circle cx="12" cy="12" r="3" /><path v-if="!passwordVisible" d="m3 3 18 18" /></svg>
                </button>
              </div>
            </template>
            <template v-else>
              <label class="login-field"><span class="login-sr-only">账号</span><input v-model.trim="registerForm.account" autocomplete="username" name="register-account" placeholder="设置账号（3–100 个字符）" type="text" :disabled="submitting || sendingCode" /></label>
              <label class="login-field"><span class="login-sr-only">密码</span><input v-model="registerForm.password" autocomplete="new-password" name="register-password" placeholder="设置密码（6–128 个字符）" type="password" :disabled="submitting || sendingCode" /></label>
              <label class="login-field"><span class="login-sr-only">确认密码</span><input v-model="registerForm.confirmPassword" autocomplete="new-password" name="confirm-password" placeholder="请再次输入密码" type="password" :disabled="submitting || sendingCode" /></label>
            </template>

            <label v-if="!privatePreview" class="login-field">
              <span class="login-sr-only">邀请码（选填）</span>
              <input v-model.trim="referralCode" name="referral-code" placeholder="邀请码（选填，可更换）" type="text" autocomplete="off" maxlength="64" :disabled="submitting || sendingCode" @blur="!submitting && validateReferral()" />
            </label>
            <button v-if="!privatePreview && linkCode" type="button" class="login-referral-change" @click="clearLink">更换邀请码</button>
            <p v-if="smsNotice" class="login-inline-notice" role="status">{{ smsNotice }}</p>
            <p v-if="errorMessage" class="login-inline-notice" role="status">{{ errorMessage }}</p>
            <p v-if="activeMode === 'login' && loginLimitMessage" role="status" class="login-inline-notice">{{ loginLimitMessage }}</p>
            <button class="login-submit" type="submit" :disabled="submitting || sendingCode || (activeMode === 'phone' && (!smsEnabled || smsLoading))">
              {{ submitting ? '验证中…' : activeMode === 'phone' ? '登录 / 注册' : activeMode === 'register' ? '创建账号' : '登录' }}
              <svg v-if="activeMode !== 'phone' && !submitting" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><path d="M4 12h15m-6-6 6 6-6 6" /></svg>
            </button>

            <label v-if="activeMode === 'phone'" class="login-consent">
              <input v-model="smsConsent" type="checkbox" :disabled="submitting || sendingCode" />
              我同意使用此手机号验证身份。未注册的手机号验证成功后将自动创建账号。
            </label>
            <nav class="login-info-links" aria-label="账号说明">
              <a href="/legal/terms.html" target="_blank" rel="noopener noreferrer">账号使用说明</a>
              <a href="/legal/privacy.html" target="_blank" rel="noopener noreferrer">数据处理说明</a>
            </nav>
          </form>

          <p v-if="!privatePreview && activeMode !== 'phone'" class="login-alternate">
            {{ activeMode === 'login' ? '还没有账号？' : '已经有账号？' }}
            <button type="button" :disabled="submitting || sendingCode" @click="switchMode(activeMode === 'login' ? 'register' : 'login')">{{ activeMode === 'login' ? '注册账号' : '立即登录' }}<span aria-hidden="true"> ↗</span></button>
          </p>
        </div>
      </section>
    </main>
    <dialog v-if="smsEnabled" ref="challengeDialog" class="login-challenge-dialog" aria-labelledby="challenge-title" aria-describedby="challenge-description" @close="resetChallenge" @cancel="sendingCode && $event.preventDefault()">
      <form class="login-challenge-form" @submit.prevent="confirmChallenge">
        <div class="login-challenge-heading">
          <h2 id="challenge-title">完成安全验证</h2>
          <button type="button" aria-label="关闭安全验证" :disabled="sendingCode" @click="challengeDialog?.close()">×</button>
        </div>
        <p id="challenge-description">请完成一道简单计算，答对后即可发送短信验证码。</p>
        <div class="login-challenge-question" aria-live="polite">
          <span>{{ challengeLoading ? '正在生成题目…' : challenge ? `${challenge.left} ${challenge.operator === '-' ? '−' : '+'} ${challenge.right} = ?` : '请重新获取题目' }}</span>
          <button type="button" :disabled="challengeLoading || sendingCode" @click="refreshChallenge">换一题</button>
        </div>
        <label class="login-field">
          <span class="login-sr-only">计算结果</span>
          <input ref="challengeInput" v-model.trim="challengeAnswer" type="text" inputmode="numeric" maxlength="2" autocomplete="off" placeholder="请输入计算结果" :disabled="challengeLoading || sendingCode || !challenge" :aria-invalid="!!challengeError" :aria-describedby="challengeError ? 'challenge-error' : undefined" />
        </label>
        <p v-if="challengeError" id="challenge-error" class="login-inline-notice" role="alert">{{ challengeError }}</p>
        <button class="login-submit" type="submit" :disabled="challengeLoading || sendingCode || !challenge || !challengeAnswer">{{ sendingCode ? '发送中…' : '验证并发送验证码' }}</button>
      </form>
    </dialog>
  </div>
</template>

<script lang="ts" src="./login-page.ts"></script>
<style src="./login-page.css"></style>
