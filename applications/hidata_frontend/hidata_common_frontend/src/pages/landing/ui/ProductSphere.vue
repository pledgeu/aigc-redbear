<template>
  <div
    class="fixed top-0 left-0 w-screen h-screen z-[-1] pointer-events-none"
    ref="container"
  ></div>
</template>

<script setup>
import { ref, onMounted, onUnmounted } from "vue";
import * as THREE from "three";

const container = ref(null);
let scene, camera, renderer, mesh, animationId;

const sphereState = {
  rotationX: 0,
  rotationY: 0,
  scale: 1,
  posX: 0,
  posY: 0,
};

defineExpose({ sphereState }); // Expose for GSAP to animate

const initThree = () => {
  scene = new THREE.Scene();
  camera = new THREE.PerspectiveCamera(
    45,
    window.innerWidth / window.innerHeight,
    0.1,
    100,
  );
  camera.position.z = 10;

  renderer = new THREE.WebGLRenderer({ alpha: true, antialias: true });
  renderer.setSize(window.innerWidth, window.innerHeight);
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  container.value.appendChild(renderer.domElement);

  // Soft studio lighting for the white product sphere
  scene.add(new THREE.AmbientLight(0xffffff, 1.2));
  const dirLight = new THREE.DirectionalLight(0xffffff, 2);
  dirLight.position.set(5, 5, 5);
  scene.add(dirLight);
  const dirLight2 = new THREE.DirectionalLight(0xffffff, 1);
  dirLight2.position.set(-5, -5, -5);
  scene.add(dirLight2);

  // Pristine white sphere
  const geometry = new THREE.SphereGeometry(2, 64, 64);
  const material = new THREE.MeshStandardMaterial({
    color: 0xffffff,
    roughness: 0.1,
    metalness: 0.1,
  });

  mesh = new THREE.Mesh(geometry, material);
  scene.add(mesh);

  const animate = () => {
    // Apply GSAP state
    mesh.rotation.x = sphereState.rotationX;
    mesh.rotation.y = sphereState.rotationY;
    mesh.scale.setScalar(sphereState.scale);
    mesh.position.set(sphereState.posX, sphereState.posY, 0);

    renderer.render(scene, camera);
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

onMounted(() => {
  initThree();
});

onUnmounted(() => {
  window.removeEventListener("resize", onResize);
  cancelAnimationFrame(animationId);
  if (renderer) renderer.dispose();
});
</script>
