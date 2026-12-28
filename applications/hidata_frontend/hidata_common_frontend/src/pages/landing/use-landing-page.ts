import { nextTick, onMounted, onUnmounted, ref } from "vue";
import gsap from "gsap";
import ScrollTrigger from "gsap/ScrollTrigger";
import Lenis from "@studio-freight/lenis";
import SplitType from "split-type";

export function useLandingPage() {
  gsap.registerPlugin(ScrollTrigger);

  const showPreloader = ref(
    sessionStorage.getItem("hidataai.landing-intro.seen") !== "1",
  );
  const color1 = ref("#00ffff");
  const color2 = ref("#ff00ff");
  const scrollVal = ref(0);

  let lenis: Lenis | null = null;
  let gsapContext: gsap.Context | null = null;
  let heroSplit: SplitType | null = null;
  const tickLenis = (time: number) => lenis?.raf(time * 1000);

  const initLenis = () => {
    if (lenis) return;
    lenis = new Lenis({
      duration: 1.2,
      easing: (time) => Math.min(1, 1.001 - Math.pow(2, -10 * time)),
      smoothWheel: true,
    });
    lenis.on("scroll", (event: { animatedScroll: number }) => {
      ScrollTrigger.update();
      scrollVal.value = event.animatedScroll;
    });
    gsap.ticker.add(tickLenis);
    gsap.ticker.lagSmoothing(0);
  };

  const initGSAP = () => {
    const mainWrapper = document.querySelector<HTMLElement>(
      ".landing-page .app-wrapper",
    );
    const horizontalSec =
      document.querySelector<HTMLElement>("#horizontal-sec");
    const horizontalContainer = document.querySelector<HTMLElement>(
      "#horizontal-container",
    );
    if (!mainWrapper || gsapContext) return;
    gsapContext = gsap.context(() => {
      heroSplit = new SplitType(".hero-line", { types: "chars" });
      gsap.from(heroSplit.chars, {
        y: "14%",
        rotationZ: 1,
        opacity: 0.72,
        stagger: 0.018,
        duration: 0.5,
        ease: "power3.out",
      });

      gsap.from(".desc-line", {
        y: "12%",
        opacity: 0.72,
        stagger: 0.05,
        duration: 0.45,
        ease: "power3.out",
        delay: 0.08,
      });

      gsap.from(".cta-line", {
        y: "12%",
        opacity: 0.75,
        duration: 0.45,
        ease: "power3.out",
        delay: 0.14,
      });

      document.querySelectorAll(".model-card").forEach((card) => {
        gsap.from(card, {
          y: 100,
          opacity: 0,
          duration: 1,
          ease: "power3.out",
          scrollTrigger: { trigger: card, start: "top 85%" },
        });
      });

      ScrollTrigger.create({
        trigger: "#models",
        start: "top center",
        onEnter: () => {
          gsap.to(color1, { value: "#ff4a00", duration: 1 });
          gsap.to(color2, { value: "#00ff66", duration: 1 });
        },
        onLeaveBack: () => {
          gsap.to(color1, { value: "#00ffff", duration: 1 });
          gsap.to(color2, { value: "#ff00ff", duration: 1 });
        },
      });

      ScrollTrigger.create({
        trigger: "#horizontal-sec",
        start: "top center",
        onEnter: () => {
          gsap.to(color1, { value: "#ffd700", duration: 1 });
          gsap.to(color2, { value: "#8a2be2", duration: 1 });
        },
        onLeaveBack: () => {
          gsap.to(color1, { value: "#ff4a00", duration: 1 });
          gsap.to(color2, { value: "#00ff66", duration: 1 });
        },
      });

      if (horizontalSec && horizontalContainer) {
        const getScrollAmount = () =>
          -(horizontalContainer.scrollWidth - window.innerWidth);
        gsap.to(horizontalContainer, {
          x: getScrollAmount,
          ease: "none",
          scrollTrigger: {
            trigger: horizontalSec,
            start: "top top",
            end: () => `+=${Math.max(0, getScrollAmount() * -1)}`,
            pin: true,
            scrub: 1,
            invalidateOnRefresh: true,
          },
        });
      }

      gsap.fromTo(
        ".footer-title",
        { scale: 0.8, opacity: 0 },
        {
          scale: 1,
          opacity: 1,
          ease: "none",
          scrollTrigger: {
            trigger: ".footer-title",
            start: "top bottom",
            end: "center center",
            scrub: true,
          },
        },
      );
    }, mainWrapper);
    ScrollTrigger.refresh();
  };

  const onPreloadComplete = async () => {
    sessionStorage.setItem("hidataai.landing-intro.seen", "1");
    showPreloader.value = false;
    await nextTick();
    initGSAP();
  };

  onMounted(async () => {
    initLenis();
    if (!showPreloader.value) {
      await nextTick();
      initGSAP();
    }
  });

  onUnmounted(() => {
    gsapContext?.revert();
    gsapContext = null;
    heroSplit?.revert();
    heroSplit = null;
    gsap.ticker.remove(tickLenis);
    lenis?.destroy();
    lenis = null;
  });

  return {
    showPreloader,
    color1,
    color2,
    scrollVal,
    onPreloadComplete,
  };
}
