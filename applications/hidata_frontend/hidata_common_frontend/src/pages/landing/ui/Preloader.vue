<template>
  <div class="preloader">
    <div class="preloader-bg-top"></div>
    <div class="preloader-bg-bottom"></div>
    <div
      class="preloader-counter"
      ref="counterEl"
    >
      {{ loadProgress }}<span>%</span>
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted, onUnmounted } from "vue";
import gsap from "gsap";

const emit = defineEmits(["complete"]);
const loadProgress = ref(0);
const counterEl = ref(null);
let progressTween;
let exitTimeline;

onMounted(() => {
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
    emit("complete");
    return;
  }
  progressTween = gsap.to(loadProgress, {
    value: 100,
    duration: 0.55,
    ease: "power2.out",
    snap: { value: 1 },
    onComplete: () => {
      loadProgress.value = 100;
      exitTimeline = gsap.timeline({ onComplete: () => emit("complete") });
      exitTimeline
        .to(counterEl.value, { opacity: 0, duration: 0.16, delay: 0.08 })
        .to(
          ".preloader-bg-top",
          { yPercent: -100, duration: 0.48, ease: "power3.inOut" },
          0.12,
        )
        .to(
          ".preloader-bg-bottom",
          { yPercent: 100, duration: 0.48, ease: "power3.inOut" },
          0.12,
        );
    },
  });
});

onUnmounted(() => {
  progressTween?.kill();
  exitTimeline?.kill();
});
</script>

<style scoped>
.preloader {
  position: fixed;
  top: 0;
  left: 0;
  width: 100vw;
  height: 100vh;
  z-index: 10000;
  display: flex;
  justify-content: center;
  align-items: center;
  pointer-events: none;
}
.preloader-bg-top,
.preloader-bg-bottom {
  position: absolute;
  left: 0;
  width: 100%;
  height: 50vh;
  background: #000;
}
.preloader-bg-top {
  top: 0;
}
.preloader-bg-bottom {
  bottom: 0;
}

.preloader-counter {
  font-size: clamp(96px, 13vw, 220px);
  font-weight: 900;
  color: #fff;
  z-index: 10001;
  mix-blend-mode: difference;
}
.preloader-counter span {
  font-size: clamp(28px, 3.5vw, 62px);
  color: #ff00ff;
}
</style>
