<template>
  <div>
    <div
      ref="cursorDot"
      class="fixed top-0 left-0 w-2 h-2 bg-white rounded-full pointer-events-none z-[9999] mix-blend-difference transform -translate-x-1/2 -translate-y-1/2"
    ></div>
    <div
      ref="cursorOutline"
      class="fixed top-0 left-0 w-10 h-10 border border-white/50 rounded-full pointer-events-none z-[9998] transform -translate-x-1/2 -translate-y-1/2 transition-all duration-300 ease-out flex items-center justify-center"
    >
      <span
        ref="cursorText"
        class="text-[8px] font-bold tracking-widest opacity-0 uppercase"
        >View</span
      >
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted, onUnmounted } from "vue";
import gsap from "gsap";

const cursorDot = ref(null);
const cursorOutline = ref(null);
const cursorText = ref(null);

let mouse = { x: 0, y: 0 };
let pos = { x: 0, y: 0 };

const updateCursor = (e) => {
  mouse.x = e.clientX;
  mouse.y = e.clientY;

  // Dot follows instantly
  if (cursorDot.value) {
    cursorDot.value.style.left = mouse.x + "px";
    cursorDot.value.style.top = mouse.y + "px";
  }
};

const render = () => {
  // Outline interpolates for smooth lag
  pos.x += (mouse.x - pos.x) * 0.15;
  pos.y += (mouse.y - pos.y) * 0.15;

  if (cursorOutline.value) {
    cursorOutline.value.style.left = pos.x + "px";
    cursorOutline.value.style.top = pos.y + "px";
  }
};

let ticker;
onMounted(() => {
  window.addEventListener("mousemove", updateCursor);
  ticker = gsap.ticker.add(render);

  // Attach magnetic hover events
  setTimeout(() => {
    document
      .querySelectorAll("a, button, .magnetic, .hover-target")
      .forEach((el) => {
        el.addEventListener("mouseenter", () => {
          gsap.to(cursorOutline.value, {
            width: 80,
            height: 80,
            backgroundColor: "rgba(255,255,255,0.1)",
            borderColor: "rgba(255,255,255,1)",
            duration: 0.3,
          });
          if (el.dataset.cursorText) {
            cursorText.value.innerText = el.dataset.cursorText;
            gsap.to(cursorText.value, { opacity: 1, duration: 0.3 });
          }
        });

        el.addEventListener("mouseleave", () => {
          gsap.to(cursorOutline.value, {
            width: 40,
            height: 40,
            backgroundColor: "transparent",
            borderColor: "rgba(255,255,255,0.5)",
            duration: 0.3,
          });
          gsap.to(cursorText.value, { opacity: 0, duration: 0.3 });

          // Reset magnetic position if any
          gsap.to(el, { x: 0, y: 0, duration: 0.5, ease: "power2.out" });
        });

        // Magnetic pull effect on the element itself
        el.addEventListener("mousemove", (e) => {
          const rect = el.getBoundingClientRect();
          const x = e.clientX - rect.left - rect.width / 2;
          const y = e.clientY - rect.top - rect.height / 2;
          gsap.to(el, {
            x: x * 0.4,
            y: y * 0.4,
            duration: 0.3,
            ease: "power2.out",
          });
        });
      });
  }, 1000); // Delay to ensure DOM is ready
});

onUnmounted(() => {
  window.removeEventListener("mousemove", updateCursor);
  gsap.ticker.remove(render);
});
</script>
