<template>
  <div
    class="fixed top-0 left-0 w-screen h-screen z-0 pointer-events-none"
    ref="container"
  ></div>
</template>

<script setup>
import { ref, onMounted, onUnmounted, watch } from "vue";
import * as THREE from "three";

const props = defineProps({
  sceneColor1: { type: String, default: "#ff00ff" }, // Magenta
  sceneColor2: { type: String, default: "#00ffff" }, // Cyan
  scrollProgress: { type: Number, default: 0 },
});

const container = ref(null);
let scene, camera, renderer, crystalMesh, animationId, clock, mouseMoveHandler;
const targetColor1 = new THREE.Color();
const targetColor2 = new THREE.Color();

const initThree = () => {
  scene = new THREE.Scene();
  // Very dark, clean background for perfect text legibility
  scene.background = new THREE.Color("#050505");
  scene.fog = new THREE.FogExp2("#050505", 0.02);

  camera = new THREE.PerspectiveCamera(
    35,
    window.innerWidth / window.innerHeight,
    0.1,
    1000,
  );
  camera.position.z = 25;

  renderer = new THREE.WebGLRenderer({
    alpha: true,
    antialias: true,
    powerPreference: "high-performance",
  });
  renderer.setSize(window.innerWidth, window.innerHeight);
  const pixelRatioCap = window.innerWidth < 768 ? 1.15 : 1.5;
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, pixelRatioCap));
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.2;
  container.value.appendChild(renderer.domElement);

  // Soft, clean lighting
  scene.add(new THREE.AmbientLight(0xffffff, 0.6));
  const mainLight = new THREE.DirectionalLight(0xffffff, 2);
  mainLight.position.set(5, 10, 7);
  scene.add(mainLight);

  const fillLight = new THREE.DirectionalLight(0xffffff, 1);
  fillLight.position.set(-5, 0, -5);
  scene.add(fillLight);

  targetColor1.set(props.sceneColor1);

  // A highly vibrant, luminous morphing fluid object
  // Shader displacement supplies the organic detail; a moderate subdivision
  // level keeps the same silhouette without delaying the first WebGL frame.
  const geometryDetail = window.innerWidth < 768 ? 14 : 32;
  const geo = new THREE.IcosahedronGeometry(6, geometryDetail);

  const mat = new THREE.ShaderMaterial({
    uniforms: {
      uTime: { value: 0 },
      uColor1: { value: targetColor1 },
      uColor2: { value: targetColor2 },
    },
    vertexShader: `
      uniform float uTime;
      varying vec2 vUv;
      varying vec3 vNormal;
      varying vec3 vPosition;

      // Simplex 3D Noise
      vec4 permute(vec4 x){return mod(((x*34.0)+1.0)*x, 289.0);}
      vec4 taylorInvSqrt(vec4 r){return 1.79284291400159 - 0.85373472095314 * r;}
      float snoise(vec3 v){
        const vec2  C = vec2(1.0/6.0, 1.0/3.0) ;
        const vec4  D = vec4(0.0, 0.5, 1.0, 2.0);
        vec3 i  = floor(v + dot(v, C.yyy) );
        vec3 x0 = v - i + dot(i, C.xxx) ;
        vec3 g = step(x0.yzx, x0.xyz);
        vec3 l = 1.0 - g;
        vec3 i1 = min( g.xyz, l.zxy );
        vec3 i2 = max( g.xyz, l.zxy );
        vec3 x1 = x0 - i1 + C.xxx;
        vec3 x2 = x0 - i2 + C.yyy;
        vec3 x3 = x0 - D.yyy;
        i = mod(i, 289.0 );
        vec4 p = permute( permute( permute(
                   i.z + vec4(0.0, i1.z, i2.z, 1.0 ))
                 + i.y + vec4(0.0, i1.y, i2.y, 1.0 ))
                 + i.x + vec4(0.0, i1.x, i2.x, 1.0 ));
        float n_ = 1.0/7.0;
        vec3  ns = n_ * D.wyz - D.xzx;
        vec4 j = p - 49.0 * floor(p * ns.z *ns.z);
        vec4 x_ = floor(j * ns.z);
        vec4 y_ = floor(j - 7.0 * x_ );
        vec4 x = x_ *ns.x + ns.yyyy;
        vec4 y = y_ *ns.x + ns.yyyy;
        vec4 h = 1.0 - abs(x) - abs(y);
        vec4 b0 = vec4( x.xy, y.xy );
        vec4 b1 = vec4( x.zw, y.zw );
        vec4 s0 = floor(b0)*2.0 + 1.0;
        vec4 s1 = floor(b1)*2.0 + 1.0;
        vec4 sh = -step(h, vec4(0.0));
        vec4 a0 = b0.xzyw + s0.xzyw*sh.xxyy ;
        vec4 a1 = b1.xzyw + s1.xzyw*sh.zzww ;
        vec3 p0 = vec3(a0.xy,h.x);
        vec3 p1 = vec3(a0.zw,h.y);
        vec3 p2 = vec3(a1.xy,h.z);
        vec3 p3 = vec3(a1.zw,h.w);
        vec4 norm = taylorInvSqrt(vec4(dot(p0,p0), dot(p1,p1), dot(p2, p2), dot(p3,p3)));
        p0 *= norm.x;
        p1 *= norm.y;
        p2 *= norm.z;
        p3 *= norm.w;
        vec4 m = max(0.6 - vec4(dot(x0,x0), dot(x1,x1), dot(x2,x2), dot(x3,x3)), 0.0);
        m = m * m;
        return 42.0 * dot( m*m, vec4( dot(p0,x0), dot(p1,x1),
                                      dot(p2,x2), dot(p3,x3) ) );
      }

      void main() {
        vUv = uv;
        vNormal = normal;

        // Morph the sphere using noise
        float noiseFreq = 0.3;
        float noiseAmp = 1.5;
        vec3 noisePos = vec3(position.x * noiseFreq + uTime * 0.2, position.y * noiseFreq + uTime * 0.3, position.z * noiseFreq);
        float noise = snoise(noisePos);

        vec3 newPosition = position + normal * noise * noiseAmp;
        vPosition = newPosition;

        gl_Position = projectionMatrix * modelViewMatrix * vec4(newPosition, 1.0);
      }
    `,
    fragmentShader: `
      uniform float uTime;
      uniform vec3 uColor1;
      uniform vec3 uColor2;
      varying vec2 vUv;
      varying vec3 vNormal;
      varying vec3 vPosition;

      void main() {
        // Create an iridescent color gradient based on position and normals
        float mixVal = dot(vNormal, vec3(0.0, 0.0, 1.0));
        mixVal = smoothstep(-0.5, 1.0, mixVal);

        // Add a pulsing glow
        float pulse = sin(uTime * 1.5 + vPosition.y * 2.0) * 0.5 + 0.5;

        // Highly saturated vibrant mix
        vec3 baseColor = mix(uColor1, uColor2, mixVal + pulse * 0.3);

        // Add fresnel rim light for that 3D glass look without being too dark
        float fresnel = dot(vNormal, vec3(0.0, 0.0, 1.0));
        fresnel = clamp(1.0 - fresnel, 0.0, 1.0);
        fresnel = pow(fresnel, 3.0);

        vec3 finalColor = baseColor + vec3(fresnel * 0.8);

        gl_FragColor = vec4(finalColor, 0.9);
      }
    `,
    transparent: true,
    wireframe: false,
  });

  crystalMesh = new THREE.Mesh(geo, mat);
  scene.add(crystalMesh);

  // Subtle floating orbs for a bit of depth, not chaotic
  const orbGeo = new THREE.SphereGeometry(0.15, 16, 16);
  const orbMat = new THREE.MeshPhysicalMaterial({
    color: 0xffffff,
    transmission: 1.0,
    ior: 1.5,
  });
  const orbs = [];
  for (let i = 0; i < 8; i++) {
    const orb = new THREE.Mesh(orbGeo, orbMat);
    orb.position.set(
      (Math.random() - 0.5) * 15,
      (Math.random() - 0.5) * 15,
      (Math.random() - 0.5) * 10,
    );
    scene.add(orb);
    orbs.push(orb);
  }

  // Mouse Interaction
  let mouseX = 0,
    mouseY = 0,
    targetX = 0,
    targetY = 0;
  const onMouseMove = (e) => {
    mouseX = e.clientX / window.innerWidth - 0.5;
    mouseY = e.clientY / window.innerHeight - 0.5;
  };
  mouseMoveHandler = onMouseMove;
  window.addEventListener("mousemove", onMouseMove);

  clock = new THREE.Clock();

  const animate = () => {
    const time = clock.getElapsedTime();

    targetX += (mouseX - targetX) * 0.05;
    targetY += (mouseY - targetY) * 0.05;

    // Smooth organic rotation
    crystalMesh.rotation.y = time * 0.1 + targetX * 0.5;
    crystalMesh.rotation.x = time * 0.05 + targetY * 0.5;

    if (mat.uniforms) {
      mat.uniforms.uTime.value = time;
      mat.uniforms.uColor1.value.lerp(targetColor1, 0.05);
      mat.uniforms.uColor2.value.lerp(targetColor2, 0.05);
    }

    // Gentle float for orbs
    orbs.forEach((orb, i) => {
      orb.position.y += Math.sin(time * 0.5 + i) * 0.005;
    });

    // Slight Camera Parallax
    camera.position.x = targetX * 3;
    camera.position.y = targetY * 3;
    camera.lookAt(scene.position);

    if (!document.hidden) renderer.render(scene, camera);
    animationId = requestAnimationFrame(animate);
  };
  animate();

  window.addEventListener("resize", onResize);
};

const onResize = () => {
  if (!camera || !renderer) return;
  camera.aspect = window.innerWidth / window.innerHeight;
  camera.updateProjectionMatrix();
  renderer.setSize(window.innerWidth, window.innerHeight);
};

watch(
  () => props.sceneColor1,
  (val) => targetColor1.set(val),
);
watch(
  () => props.sceneColor2,
  (val) => targetColor2.set(val),
);

onMounted(() => initThree());
onUnmounted(() => {
  window.removeEventListener("resize", onResize);
  if (mouseMoveHandler)
    window.removeEventListener("mousemove", mouseMoveHandler);
  cancelAnimationFrame(animationId);
  if (scene) {
    scene.traverse((object) => {
      if (!object.isMesh) return;
      object.geometry?.dispose?.();
      const materials = Array.isArray(object.material)
        ? object.material
        : [object.material];
      materials.forEach((material) => material?.dispose?.());
    });
  }
  if (renderer) {
    renderer.dispose();
    renderer.domElement?.remove();
  }
});
</script>
