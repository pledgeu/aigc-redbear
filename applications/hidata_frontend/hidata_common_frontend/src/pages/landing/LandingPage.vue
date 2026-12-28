<template>
  <div class="landing-page">
    <div class="app-wrapper bg-transparent overflow-x-hidden text-white">
      <CustomCursor />

      <!-- Epic Cinematic Preloader (Independent Component) -->
      <Preloader v-if="showPreloader" @complete="handlePreloadComplete" />

      <!-- WebGL Background -->
      <Background3D
        v-if="showBackground"
        :scene-color1="color1"
        :scene-color2="color2"
        :scroll-progress="scrollVal"
      />

      <main class="relative z-10 w-full">
        <!-- HERO -->
        <section
          class="landing-hero h-screen w-full flex flex-col justify-center relative overflow-hidden"
          id="hero"
        >
          <div class="landing-hero__content z-10 relative">
            <h1 class="landing-hero__title font-black tracking-tight mb-6">
              <div class="overflow-hidden">
                <div class="hero-line">一站式 AI</div>
              </div>
              <div class="overflow-hidden">
                <div class="hero-line">视觉创作平台</div>
              </div>
            </h1>
            <div
              class="landing-hero__description font-light text-white/90 leading-relaxed mt-4"
            >
              <div class="overflow-hidden">
                <div class="desc-line">
                  一句创意，生成高质量图片与流畅视频。
                </div>
              </div>
              <div class="overflow-hidden">
                <div class="desc-line">
                  覆盖创意视频、商品详情图与广告素材。
                </div>
              </div>
            </div>

            <!-- Call to Action -->
            <div class="overflow-hidden mt-12">
              <div class="cta-line">
                <RouterLink
                  to="/login"
                  class="px-10 py-4 rounded-full bg-white text-black font-bold text-xl hover-target inline-flex items-center gap-3 transition-transform duration-500 hover:scale-[1.03] hover:shadow-[0_0_30px_rgba(255,255,255,0.3)]"
                  data-cursor-text="GO"
                >
                  开始创作
                  <span class="text-2xl font-light leading-none">↗</span>
                </RouterLink>
              </div>
            </div>
          </div>
        </section>

        <!-- Model Showcase (Vertical Staggered Cards) -->
        <section
          class="landing-content-section min-h-screen py-32 relative"
          id="models"
        >
          <h2
            class="text-4xl md:text-6xl font-bold mb-24 split-text-models tracking-tight"
          >
            AI 视觉创作
          </h2>

          <div class="flex flex-col gap-32">
            <!-- Model 1 -->
            <div
              class="model-card flex flex-col md:flex-row items-center gap-10 hover-target group"
              data-cursor-text="EXPLORE"
            >
              <div
                class="w-full md:w-1/2 h-[40vh] md:h-[60vh] rounded-3xl bg-gradient-to-br from-white/10 to-transparent border border-white/10 backdrop-blur-md overflow-hidden relative"
              >
                <img
                  :src="seedanceImage"
                  alt="视频创作示例"
                  loading="lazy"
                  decoding="async"
                  class="absolute inset-0 w-full h-full object-cover opacity-50 mix-blend-overlay group-hover:scale-105 transition-transform duration-1000"
                />
              </div>
              <div class="w-full md:w-1/2 space-y-6">
                <div
                  class="text-sm font-bold tracking-widest text-[#00ffff] uppercase"
                >
                  Video Generation
                </div>
                <h3 class="text-5xl md:text-7xl font-black">视频生成</h3>
                <p class="text-xl text-white/60 leading-relaxed max-w-lg">
                  将文字、参考图与分镜快速转化为连贯视频，稳定呈现人物动作、镜头运动和电影级画面，适用于产品视频与广告制作。
                </p>
              </div>
            </div>

            <!-- Model 2 -->
            <div
              class="model-card flex flex-col md:flex-row-reverse items-center gap-10 hover-target group"
              data-cursor-text="EXPLORE"
            >
              <div
                class="w-full md:w-1/2 h-[40vh] md:h-[60vh] rounded-3xl bg-gradient-to-bl from-white/10 to-transparent border border-white/10 backdrop-blur-md overflow-hidden relative"
              >
                <img
                  :src="image2Image"
                  alt="图像合成示例"
                  loading="lazy"
                  decoding="async"
                  class="absolute inset-0 w-full h-full object-cover opacity-50 mix-blend-overlay group-hover:scale-105 transition-transform duration-1000"
                />
              </div>
              <div
                class="w-full md:w-1/2 space-y-6 md:text-right flex flex-col items-start md:items-end"
              >
                <div
                  class="text-sm font-bold tracking-widest text-[#ff00ff] uppercase"
                >
                  Image Synthesis
                </div>
                <h3 class="text-5xl md:text-7xl font-black">图像合成</h3>
                <p
                  class="text-xl text-white/60 leading-relaxed max-w-lg text-left md:text-right"
                >
                  面向角色设定、场景图、漫剧关键帧和商品详情图的高质量生图引擎，准确理解中文描述，呈现真实光影、材质与商业级细节。
                </p>
              </div>
            </div>

            <!-- Model 3 -->
            <div
              class="model-card flex flex-col md:flex-row items-center gap-10 hover-target group"
              data-cursor-text="EXPLORE"
            >
              <div
                class="w-full md:w-1/2 h-[40vh] md:h-[60vh] rounded-3xl bg-gradient-to-br from-white/10 to-transparent border border-white/10 backdrop-blur-md overflow-hidden relative"
              >
                <img
                  :src="nanoBananaImage"
                  alt="创意编辑示例"
                  loading="lazy"
                  decoding="async"
                  class="absolute inset-0 w-full h-full object-cover opacity-50 mix-blend-overlay group-hover:scale-105 transition-transform duration-1000"
                />
              </div>
              <div class="w-full md:w-1/2 space-y-6">
                <div
                  class="text-sm font-bold tracking-widest text-[#ff4a00] uppercase"
                >
                  Creative Engine
                </div>
                <h3 class="text-5xl md:text-7xl font-black">创意编辑</h3>
                <p class="text-xl text-white/60 leading-relaxed max-w-lg">
                  灵活完成图片编辑、产品换景、风格迁移与创意延展，从二次元漫剧到
                  3D 潮玩和品牌视觉，让已有素材快速生成更多版本。
                </p>
              </div>
            </div>
          </div>
        </section>

        <!-- Use Cases (Horizontal Scroll Gallery) -->
        <section class="h-screen relative bg-black/50" id="horizontal-sec">
          <div class="sticky top-0 h-screen flex items-center overflow-hidden">
            <div
              class="flex gap-20 px-10 md:px-20 w-max items-center"
              id="horizontal-container"
            >
              <div class="w-[30vw] flex-shrink-0 flex items-center gap-10">
                <h2
                  class="text-6xl md:text-8xl font-black leading-tight split-text-cases"
                >
                  从创意<br />到成片
                </h2>
              </div>

              <!-- Case 1 -->
              <div class="w-[60vw] flex-shrink-0">
                <div
                  class="h-[70vh] backdrop-blur-2xl bg-white/5 border border-white/10 rounded-[40px] p-12 flex flex-col justify-end hover-target relative overflow-hidden group"
                  data-cursor-text="VIEW"
                >
                  <div
                    class="absolute inset-0 bg-gradient-to-t from-black/80 to-transparent z-10"
                  ></div>
                  <img
                    :src="caseProductImage"
                    alt="AI 商品详情图案例"
                    loading="lazy"
                    decoding="async"
                    class="absolute inset-0 w-full h-full object-cover opacity-60 group-hover:scale-105 transition-transform duration-1000"
                  />
                  <div class="relative z-20">
                    <h3 class="text-5xl font-bold mb-4">商品详情图</h3>
                    <p class="text-xl text-white/70 max-w-md">
                      上传产品图即可生成场景图、模特图、卖点特写和多尺寸商品素材，减少重复拍摄，更高效地完成产品视觉内容。
                    </p>
                  </div>
                </div>
              </div>

              <!-- Case 2 -->
              <div class="w-[60vw] flex-shrink-0">
                <div
                  class="h-[70vh] backdrop-blur-2xl bg-white/5 border border-white/10 rounded-[40px] p-12 flex flex-col justify-end hover-target relative overflow-hidden group"
                  data-cursor-text="CREATE"
                >
                  <div
                    class="absolute inset-0 bg-gradient-to-t from-black/80 to-transparent z-10"
                  ></div>
                  <img
                    :src="caseMultimodalImage"
                    alt="AI 多模态生成案例"
                    loading="lazy"
                    decoding="async"
                    class="absolute inset-0 w-full h-full object-cover opacity-60 group-hover:scale-105 transition-transform duration-1000"
                  />
                  <div class="relative z-20">
                    <h3 class="text-5xl font-bold mb-4">生图与生视频</h3>
                    <p class="text-xl text-white/70 max-w-md">
                      支持文生图、参考图编辑、图生视频与多素材创作，在同一张画布中连接创意、素材和生成结果。
                    </p>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </section>

        <!-- Footer -->
        <section
          class="min-h-screen flex flex-col items-center justify-center relative overflow-hidden py-20 px-10"
        >
          <div class="text-center z-10">
            <p class="text-2xl text-white/60 mb-6">
              把创意变成可发布的图片与视频
            </p>
            <RouterLink
              to="/login"
              class="block text-[12vw] font-black tracking-tighter footer-title hover-target"
              data-cursor-text="START"
            >
              立即开始生成
            </RouterLink>
          </div>
        </section>
      </main>
    </div>
  </div>
</template>

<script setup lang="ts">
import { defineAsyncComponent, onBeforeUnmount, onMounted, ref } from "vue";
import CustomCursor from "./ui/CustomCursor.vue";
import Preloader from "./ui/Preloader.vue";
import seedanceImage from "@/shared/assets/images/marketing/seedance2_video.optimized.jpg";
import image2Image from "@/shared/assets/images/marketing/image2_synth.optimized.jpg";
import nanoBananaImage from "@/shared/assets/images/marketing/nano_banana_creative.optimized.jpg";
import caseProductImage from "@/shared/assets/images/marketing/case_product.optimized.jpg";
import caseMultimodalImage from "@/shared/assets/images/marketing/case_multimodal.optimized.jpg";
import { useLandingPage } from "./use-landing-page";
import "./landing-page.css";

const Background3D = defineAsyncComponent(
  () => import("./ui/Background3D.vue"),
);
const showBackground = ref(false);
let backgroundHandle = 0;
let backgroundScheduledWithIdle = false;

const {
  showPreloader,
  color1,
  color2,
  scrollVal,
  onPreloadComplete: completePreload,
} = useLandingPage();

const scheduleBackground = () => {
  if (showBackground.value || backgroundHandle) return;
  const reveal = () => {
    backgroundHandle = 0;
    showBackground.value = true;
  };
  if (window.requestIdleCallback) {
    backgroundScheduledWithIdle = true;
    backgroundHandle = window.requestIdleCallback(reveal, { timeout: 1400 });
    return;
  }
  backgroundScheduledWithIdle = false;
  backgroundHandle = window.setTimeout(reveal, 240);
};

const handlePreloadComplete = async () => {
  await completePreload();
  scheduleBackground();
};

onMounted(() => {
  // Keep WebGL parsing/initialization away from the first semantic paint and
  // the intro animation. It is decorative and can safely start while idle.
  if (!showPreloader.value) scheduleBackground();
});

onBeforeUnmount(() => {
  if (!backgroundHandle) return;
  if (backgroundScheduledWithIdle && window.cancelIdleCallback) {
    window.cancelIdleCallback(backgroundHandle);
  } else {
    window.clearTimeout(backgroundHandle);
  }
});
</script>
