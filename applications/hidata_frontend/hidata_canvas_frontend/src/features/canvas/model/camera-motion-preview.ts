/** Original harbor environment and directional character plates, filmed with the preset trajectories. */
import * as THREE from "three";
import { GroundedSkybox } from "three/examples/jsm/objects/GroundedSkybox.js";
export type CameraPose = {
  position: [number, number, number];
  target: [number, number, number];
  fov: number;
  roll: number;
  actor: [number, number, number];
};
export function cameraMotionPose(id: string, progress: number): CameraPose {
  const t = Math.max(0, Math.min(1, progress)),
    a = t * Math.PI * 2;
  const pose: CameraPose = {
    position: [6, 3.65, 12],
    target: [0, 1.7, 0],
    fov: 43,
    roll: 0,
    actor: [0, 0, 0],
  };
  const orbit = (angle: number, height = 6, radius = 13) => {
    pose.position = [
      Math.sin(angle) * radius,
      height,
      Math.cos(angle) * radius,
    ];
  };
  switch (Number(id.replace("motion-", ""))) {
    case 1:
      pose.actor = [Math.sin(a) * 1.5, 0, 0];
      break;
    case 2:
      pose.actor = [t * 5 - 2.5, 0, 0];
      pose.position[0] += pose.actor[0];
      pose.target[0] = pose.actor[0];
      break;
    case 3:
      orbit(a * 0.7, 3 + t * 15);
      break;
    case 4:
      orbit(a * 0.7, 18 - t * 15);
      break;
    case 5:
      pose.target[1] = -1 + t * 9;
      break;
    case 6:
      pose.target[1] = 8 - t * 9;
      break;
    case 7:
      pose.target[0] = 4 - t * 8;
      break;
    case 8:
      pose.target[0] = -4 + t * 8;
      break;
    case 9:
      pose.position[1] = 2 + t * 12;
      pose.target[1] = pose.position[1] - 3;
      break;
    case 10:
      pose.position[1] = 14 - t * 12;
      pose.target[1] = pose.position[1] - 3;
      break;
    case 11:
      pose.position[0] = 3 - t * 6;
      pose.target[0] = pose.position[0];
      break;
    case 12:
      pose.position[0] = -3 + t * 6;
      pose.target[0] = pose.position[0];
      break;
    case 13:
      pose.position = [4 - t * 3, 3, 17 - t * 11];
      break;
    case 14:
      pose.position = [1 + t * 3, 3, 6 + t * 11];
      break;
    case 15:
      pose.fov = 65 - t * 42;
      break;
    case 16:
      pose.fov = 23 + t * 42;
      break;
    case 17: {
      const d = 7 + t * 12;
      pose.position = [0, 2, d];
      pose.fov = THREE.MathUtils.radToDeg(2 * Math.atan(3.2 / d));
      break;
    }
    case 18:
      orbit(a * 0.75);
      break;
    case 19:
      pose.roll = a;
      break;
    case 20:
      pose.position = [t * 2, 2, 8 - t * 7];
      pose.target = [t * 2, 2, -8];
      pose.roll = Math.sin(t * 24) * 0.02;
      break;
    case 21:
      pose.position = [-12 + t * 22, 6 + t * 3, 15 - t * 18];
      pose.target = [0, 1, 0];
      break;
    case 22:
      pose.position = [10 - t * 15, 25, 12 - t * 10];
      break;
    case 23:
      pose.position[0] += Math.sin(t * 38) * 0.15;
      pose.position[1] += Math.cos(t * 29) * 0.12;
      pose.roll = Math.sin(t * 33) * 0.015;
      break;
    case 24:
      pose.position[2] = 15 - t * 4;
      break;
    case 25:
      pose.position[2] = 19 - t * t * 13;
      break;
    case 26:
      pose.position[2] = 6 + Math.sqrt(t) * 18;
      break;
    case 27:
    case 28: {
      const side = id === "motion-27" ? -1 : 1;
      pose.actor = [0, 0, -t * 5];
      pose.position = [side * 7, 3, 2 - t * 5];
      pose.target = [0, 1.7, -t * 5];
      break;
    }
    case 29:
      pose.actor = [0, 0, t * 5];
      pose.position = [0, 3, 8 + t * 5];
      pose.target = [0, 1.7, t * 5];
      break;
    case 30:
      pose.actor = [0, 0, -t * 5];
      pose.position = [0, 3, 8 - t * 5];
      pose.target = [0, 1.7, -t * 5];
      break;
    case 31:
      pose.position = [6 - t * 2, 0.7, 12 - t * 5];
      pose.target = [0, 2, 0];
      break;
    case 32:
      pose.position = [8 - t * 5, 13, 8];
      break;
    case 33:
      pose.position = [0.1, 24, 1 - t * 5];
      pose.target = [0, 0, 1 - t * 5];
      break;
    case 34:
      pose.position = [-6, 0.8, 18 - t * 22];
      pose.target = [-4, 1, -12];
      break;
    case 35:
      pose.position = [-4, 3, 14 - t * 25];
      pose.target = [-4, 3, -18];
      break;
    case 36:
      pose.position = [-12 + t * 14, 3, 9];
      pose.target = [0, 1.7, 0];
      break;
    case 37:
      pose.position = [0, 2 + t * 13, 10 - t * 20];
      break;
    case 38:
      orbit(t * Math.PI);
      break;
    case 39:
      orbit(a);
      break;
    case 40:
      pose.position = [2, 2, 15 - t * 9];
      pose.target = [0, t * 6, 0];
      break;
    case 41:
      pose.position = [3 + t * 7, 2 + t * 14, 6 + t * 10];
      break;
    case 42:
      orbit(-0.9 + t * 2);
      pose.position[0] += (1 - t) * 4;
      break;
    case 43:
      pose.target = [Math.tan((t - 0.5) * 2) * 12, 2, 0];
      break;
    case 44:
      pose.position[2] = 19 - t * t * 12;
      break;
    case 45:
      pose.position[2] = 19 - (1 - (1 - t) ** 3) * 12;
      break;
    case 46:
      pose.position = [12, 5, 26 - t * 7];
      pose.fov = 23;
      break;
    case 47:
      pose.position = [2, 2, 10 - t * 6];
      pose.fov = 75;
      break;
    case 48:
      pose.position = [8, 4, 11];
      pose.fov = 35;
      break;
  }
  return pose;
}
let shared: ReturnType<typeof createScene> | undefined;
let consumers = 0;
export function acquireCameraPreview() {
  shared ||= createScene();
  consumers++;
  return shared;
}
export function releaseCameraPreview() {
  consumers--;
  if (consumers <= 0 && shared) {
    shared.dispose();
    shared = undefined;
    consumers = 0;
  }
}
function createScene() {
  const width = 448, height = 280;
  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
  renderer.setSize(width, height);
  renderer.setClearColor(0, 0);
  const scene = new THREE.Scene();
  const background = new THREE.Group();
  scene.add(background);
  const camera = new THREE.PerspectiveCamera(43, width / height, 0.05, 200);
  const manager = new THREE.LoadingManager();
  const ready = new Promise<void>((resolve, reject) => {
    manager.onLoad = resolve;
    manager.onError = url => reject(new Error('无法读取运镜素材 ' + url));
  });
  const loader = new THREE.TextureLoader(manager);
  function load(url: URL) {
    const texture = loader.load(url.href);
    texture.colorSpace = THREE.SRGBColorSpace;
    return texture;
  }
  const panorama = load(new URL('../../../shared/assets/camera-motion/harbor-panorama.webp', import.meta.url));
  const front = load(new URL('../../../shared/assets/camera-motion/traveler-front.webp', import.meta.url));
  const side = load(new URL('../../../shared/assets/camera-motion/traveler-side.webp', import.meta.url));
  const back = load(new URL('../../../shared/assets/camera-motion/traveler-back.webp', import.meta.url));
  const overhead = load(new URL('../../../shared/assets/camera-motion/traveler-overhead.webp', import.meta.url));
  const sky = new GroundedSkybox(panorama, 3.3, 88, 96);
  sky.position.set(3.2, 3.3, 6);
  sky.rotation.y = -0.12;
  sky.renderOrder = -4;
  background.add(sky);

  // Low harbor posts on the waterfront provide near-field parallax on tracking shots.
  const pier = new THREE.Group();
  const postGeometry = new THREE.CylinderGeometry(0.12, 0.16, 0.74, 20);
  const capGeometry = new THREE.CylinderGeometry(0.23, 0.22, 0.12, 24);
  const iron = new THREE.MeshStandardMaterial({ color: '#253643', metalness: 0.4, roughness: 0.6 });
  const capMaterial = new THREE.MeshStandardMaterial({ color: '#795945', roughness: 0.7 });
  for (let i = -2; i <= 2; i++) {
    const post = new THREE.Mesh(postGeometry, iron);
    post.position.set(i * 3.8, 0.37, -5.1);
    const cap = new THREE.Mesh(capGeometry, capMaterial);
    cap.position.set(post.position.x, 0.78, post.position.z);
    pier.add(post, cap);
  }
  background.add(pier);
  scene.add(new THREE.HemisphereLight('#c1dae9', '#4a5861', 1.5));
  const lamp = new THREE.DirectionalLight('#ffd59e', 2.4);
  lamp.position.set(-6, 7, -4);
  scene.add(lamp);

  const subject = new THREE.Group();
  scene.add(subject);
  const plate = new THREE.PlaneGeometry().translate(0, 0.5, 0);
  const film = new THREE.MeshBasicMaterial({ map: front, transparent: true, depthWrite: false, side: THREE.DoubleSide });
  const person = new THREE.Mesh(plate, film);
  const reflectedFilm = film.clone();
  reflectedFilm.opacity = 0.14;
  const reflection = new THREE.Mesh(plate, reflectedFilm);
  reflection.renderOrder = -2;
  subject.add(reflection, person);

  const shade = document.createElement('canvas');
  shade.width = shade.height = 96;
  const ink = shade.getContext('2d')!;
  const gradient = ink.createRadialGradient(48, 48, 0, 48, 48, 48);
  gradient.addColorStop(0, 'rgba(5,12,18,.62)');
  gradient.addColorStop(0.35, 'rgba(5,12,18,.34)');
  gradient.addColorStop(1, 'rgba(5,12,18,0)');
  ink.fillStyle = gradient;
  ink.fillRect(0, 0, 96, 96);
  const shadowMap = new THREE.CanvasTexture(shade);
  const shadowMaterial = new THREE.MeshBasicMaterial({ map: shadowMap, transparent: true, depthWrite: false });
  const shadowGeometry = new THREE.PlaneGeometry(2.3, 1.2);
  const shadow = new THREE.Mesh(shadowGeometry, shadowMaterial);
  shadow.rotation.x = -Math.PI / 2;
  shadow.position.y = 0.012;
  shadow.renderOrder = -1;
  subject.add(shadow);

  function placeTraveler() {
    const x = camera.position.x - subject.position.x, z = camera.position.z - subject.position.z;
    const yaw = Math.atan2(x, z);
    const elevation = Math.atan2(camera.position.y - 1.3, Math.hypot(x, z));
    const birdseye = elevation > 1.12;
    const angle = Math.abs(yaw);
    const view = birdseye ? overhead : angle < 0.98 ? front : angle > 2.28 ? back : side;
    const height = birdseye ? 1.35 : 3.3;
    const w = height * view.image.width / view.image.height;
    film.map = reflectedFilm.map = view;
    person.scale.set(view === side && x < 0 ? -w : w, height, 1);
    person.rotation.order = 'YXZ';
    person.rotation.set(birdseye ? -Math.PI / 2 : -Math.max(0, elevation - 0.55) * 0.6, birdseye ? 0 : yaw, 0);
    person.position.set(0, birdseye ? 2.5 : 0.02, birdseye ? 0.65 : 0);
    reflection.visible = !birdseye;
    reflection.rotation.y = yaw;
    reflection.scale.set(person.scale.x, -height * 0.82, 1);
  }

  return {
    ready,
    draw(canvas: HTMLCanvasElement, id: string, t: number) {
      const pose = cameraMotionPose(id, t);
      camera.position.set(...pose.position).multiplyScalar(0.57);
      subject.position.set(...pose.actor).multiplyScalar(0.57);
      camera.fov = pose.fov;
      camera.lookAt(pose.target[0] * 0.57, 1.75 + (pose.target[1] - 1.7) * 0.57, pose.target[2] * 0.57);
      camera.rotateZ(pose.roll);
      camera.updateProjectionMatrix();
      placeTraveler();
      const ctx = canvas.getContext('2d');
      if (!ctx) return;
      ctx.clearRect(0, 0, width, height);
      if (id !== 'motion-48') {
        renderer.render(scene, camera);
        ctx.drawImage(renderer.domElement, 0, 0);
        return;
      }
      // Rack focus between the quay and the traveler at the same fixed camera position.
      subject.visible = false;
      renderer.render(scene, camera);
      ctx.filter = 'blur(' + (2.8 * (1 - t)) + 'px)';
      ctx.drawImage(renderer.domElement, 0, 0);
      subject.visible = true;
      background.visible = false;
      renderer.render(scene, camera);
      ctx.filter = 'blur(' + (3 * t) + 'px)';
      ctx.drawImage(renderer.domElement, 0, 0);
      ctx.filter = 'none';
      background.visible = true;
    },
    dispose() {
      for (const texture of [panorama, front, side, back, overhead, shadowMap]) texture.dispose();
      for (const geometry of [sky.geometry, plate, postGeometry, capGeometry, shadowGeometry]) geometry.dispose();
      for (const material of [sky.material, film, reflectedFilm, iron, capMaterial, shadowMaterial]) material.dispose();
      renderer.dispose();
    },
  };
}
