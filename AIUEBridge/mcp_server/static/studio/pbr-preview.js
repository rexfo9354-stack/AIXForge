/* PBR 预览只在浏览器里跑，不向 ComfyUI 提交任务。 */
const PbrPreview = (() => {
  const FASTHDR = {
    ballroom: "https://cdn.needle.tools/static/hdris/ballroom_2k.pmrem.ktx2",
    "brown photostudio": "https://cdn.needle.tools/static/hdris/brown_photostudio_02_2k.pmrem.ktx2",
    "cape hill": "https://cdn.needle.tools/static/hdris/cape_hill_2k.pmrem.ktx2",
    cannon: "https://cdn.needle.tools/static/hdris/cannon_2k.pmrem.ktx2",
    "metro noord": "https://cdn.needle.tools/static/hdris/metro_noord_2k.pmrem.ktx2",
    "the sky is on fire": "https://cdn.needle.tools/static/hdris/the_sky_is_on_fire_2k.pmrem.ktx2",
    "studio small 09": "https://cdn.needle.tools/static/hdris/studio_small_09_2k.pmrem.ktx2",
    "wide street 01": "https://cdn.needle.tools/static/hdris/wide_street_01_2k.pmrem.ktx2",
  };
  const BACKGROUNDS = {
    dark: 0x0d0f14,
    mid: 0x8a8f98,
    light: 0xe8edf5,
    grid: 0x141820,
  };

  function mount(canvas, onRotate, options = {}) {
    const THREE = window.THREE;
    if (!THREE) {
      return { update() {}, loadGlb() { return Promise.resolve(); }, spinBy() {}, dispose() {} };
    }
    const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: Boolean(options.alpha) });
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(40, 1, 0.1, 100);
    camera.position.set(0, 0.2, 3.2);
    const lights = [];
    const material = new THREE.MeshStandardMaterial({ color: 0xffffff, roughness: 1, metalness: 0 });
    const mesh = new THREE.Mesh(new THREE.SphereGeometry(1, 64, 32), material);
    const orbit = new THREE.Group();
    scene.add(orbit);
    orbit.add(mesh);
    let subject = orbit;
    let modelRoot = null;
    const loader = new THREE.TextureLoader();
    const ktx2 = window.KTX2Loader ? new window.KTX2Loader().detectSupport(renderer) : null;
    const textures = {};
    let envTexture = null;
    let envName = "";
    let envToken = 0;
    let frame = 0;
    let running = false;
    let active = true;
    let drag = null;
    let inertiaFrame = 0;
    let zoomFrame = 0;
    let pinchDistance = 0;
    const velocity = { x: 0, y: 0 };
    const zoom = { current: 1, target: 1 };
    // 旋转手感：拖拽更稳、松手后只保留轻惯性并快速收敛
    const DRAG_SENS = 0.006;       // 弧度/像素（原 0.008）
    const INERTIA_GAIN = 0.45;     // 松手时保留的角速度比例
    const MAX_VELOCITY = 0.05;     // 惯性角速度上限（弧度/帧），防止甩飞
    const DAMPING = 0.89;          // 每帧衰减（原 0.92，收得更快）
    const STOP_EPSILON = 0.0012;   // 低于此角速度立即停住，不拖尾
    const IDLE_RELEASE_MS = 90;    // 停住超过此时长再松手，视为精确定位，不滑行
    const nowMs = () => (window.performance && window.performance.now) ? window.performance.now() : Date.now();
    const clampVelocity = (v) => Math.min(MAX_VELOCITY, Math.max(-MAX_VELOCITY, v));

    function rotateEnvironment(x, y) {
      if (scene.backgroundRotation) scene.backgroundRotation.set(x, y, 0);
      if (scene.environmentRotation) scene.environmentRotation.set(x, y, 0);
    }

    function reportRotation() {
      if (onRotate) onRotate(subject.rotation.x * 180 / Math.PI, subject.rotation.y * 180 / Math.PI);
    }

    function applyRotation(x, y) {
      subject.rotation.x = x;
      subject.rotation.y = y;
      rotateEnvironment(x, y);
      reportRotation();
      renderOnce();
    }

    function stepInertia() {
      velocity.x *= DAMPING;
      velocity.y *= DAMPING;
      if (Math.abs(velocity.x) < STOP_EPSILON) velocity.x = 0;
      if (Math.abs(velocity.y) < STOP_EPSILON) velocity.y = 0;
      if (velocity.x || velocity.y) {
        applyRotation(subject.rotation.x + velocity.x, subject.rotation.y + velocity.y);
        inertiaFrame = requestAnimationFrame(stepInertia);
      } else {
        inertiaFrame = 0;
      }
    }

    function stepZoom() {
      const delta = zoom.target - zoom.current;
      if (Math.abs(delta) < 0.001) {
        zoom.current = zoom.target;
        zoomFrame = 0;
      } else {
        zoom.current += delta * 0.22;
        zoomFrame = requestAnimationFrame(stepZoom);
      }
      subject.scale.setScalar(zoom.current);
      renderOnce();
    }

    function setZoom(next) {
      zoom.target = Math.min(3, Math.max(0.55, next));
      if (!zoomFrame) zoomFrame = requestAnimationFrame(stepZoom);
    }

    canvas.addEventListener("pointerdown", (event) => {
      if (!active) return;
      if (inertiaFrame) cancelAnimationFrame(inertiaFrame);
      inertiaFrame = 0;
      velocity.x = 0;
      velocity.y = 0;
      drag = {
        lastX: event.clientX,
        lastY: event.clientY,
        lastTime: nowMs(),
        rx: subject.rotation.x,
        ry: subject.rotation.y,
      };
      try { canvas.setPointerCapture(event.pointerId); } catch (err) { /* 某些浏览器不支持 */ }
    });
    window.addEventListener("pointerup", () => {
      if (!active || !drag) return;
      const idle = nowMs() - drag.lastTime;
      drag = null;
      // 已经停住再松手，说明是在精确定位，不应再滑行
      if (idle > IDLE_RELEASE_MS) {
        velocity.x = 0;
        velocity.y = 0;
      } else {
        velocity.x = clampVelocity(velocity.x * INERTIA_GAIN);
        velocity.y = clampVelocity(velocity.y * INERTIA_GAIN);
      }
      if ((velocity.x || velocity.y) && !inertiaFrame) inertiaFrame = requestAnimationFrame(stepInertia);
    });
    window.addEventListener("pointermove", (event) => {
      if (!active || !drag) return;
      const now = nowMs();
      const stepX = event.clientX - drag.lastX;
      const stepY = event.clientY - drag.lastY;
      if (!stepX && !stepY) {
        // 指针停住：收掉残余速度且不刷新最后移动时间，
        // 这样「停住再松手」不会突然甩出去
        velocity.x *= 0.5;
        velocity.y *= 0.5;
        return;
      }
      const dt = Math.min(50, Math.max(8, now - drag.lastTime));
      drag.lastX = event.clientX;
      drag.lastY = event.clientY;
      drag.lastTime = now;
      // 速度只取「本次手势的瞬时增量」，并按 60fps 归一化，
      // 避免累计位移或高刷/丢帧让松手瞬间飞转
      const frameScale = 16.7 / dt;
      const radX = stepY * DRAG_SENS * frameScale;
      const radY = stepX * DRAG_SENS * frameScale;
      // 低通平滑，抑制单点抖动
      velocity.x = velocity.x * 0.5 + radX * 0.5;
      velocity.y = velocity.y * 0.5 + radY * 0.5;
      // 实际旋转量只跟随真实鼠标位移，不按时间放大
      drag.rx += stepY * DRAG_SENS;
      drag.ry += stepX * DRAG_SENS;
      applyRotation(drag.rx, drag.ry);
    });
    canvas.addEventListener("wheel", (event) => {
      if (!active) return;
      event.preventDefault();
      setZoom(zoom.target * Math.exp(-event.deltaY * 0.0012));
    }, { passive: false });
    canvas.addEventListener("touchstart", (event) => {
      if (event.touches.length === 2) {
        drag = null;
        velocity.x = 0;
        velocity.y = 0;
        pinchDistance = Math.hypot(
          event.touches[0].clientX - event.touches[1].clientX,
          event.touches[0].clientY - event.touches[1].clientY
        );
      }
    }, { passive: true });
    canvas.addEventListener("touchmove", (event) => {
      if (event.touches.length !== 2 || !pinchDistance) return;
      event.preventDefault();
      const distance = Math.hypot(
        event.touches[0].clientX - event.touches[1].clientX,
        event.touches[0].clientY - event.touches[1].clientY
      );
      setZoom(zoom.target * (distance / pinchDistance));
      pinchDistance = distance;
    }, { passive: false });
    canvas.addEventListener("touchend", () => { pinchDistance = 0; });

    let sizeW = 0;
    let sizeH = 0;
    let sizeRatio = 0;
    function syncSize(quality) {
      const ratio = quality === "low" ? 0.6 : Math.min(window.devicePixelRatio || 1, 2);
      const width = canvas.clientWidth || 640;
      const height = canvas.clientHeight || 480;
      // 尺寸没变就不重建 framebuffer，让惯性/缩放动画每帧只做一次 render
      if (width === sizeW && height === sizeH && ratio === sizeRatio) return;
      sizeW = width;
      sizeH = height;
      sizeRatio = ratio;
      renderer.setPixelRatio(ratio);
      renderer.setSize(width, height, false);
      camera.aspect = width / Math.max(height, 1);
      camera.updateProjectionMatrix();
    }

    function resize(quality) {
      renderer.__quality = quality;
      syncSize(quality);
    }

    function setLights(preset) {
      for (const light of lights) scene.remove(light);
      lights.length = 0;
      const add = (light) => {
        lights.push(light);
        scene.add(light);
      };
      if (preset === "none") return;
      if (preset === "outdoor") {
        add(new THREE.HemisphereLight(0xffffff, 0x445566, 0.7));
        const sun = new THREE.DirectionalLight(0xfff2dd, 1.4);
        sun.position.set(3, 4, 2);
        add(sun);
      } else if (preset === "dim") {
        add(new THREE.AmbientLight(0xffffff, 0.15));
        const key = new THREE.DirectionalLight(0xffffff, 0.45);
        key.position.set(-2, 2, 3);
        add(key);
      } else {
        add(new THREE.AmbientLight(0xffffff, 0.25));
        const key = new THREE.DirectionalLight(0xffffff, 1.15);
        key.position.set(2.5, 3, 4);
        add(key);
        const fill = new THREE.DirectionalLight(0x9ec5ff, 0.35);
        fill.position.set(-3, 1, 2);
        add(fill);
      }
    }

    function makeGeometry(model, quality, displaced) {
      const detail = quality === "low" ? 32 : (displaced ? 160 : 64);
      if (model === "plane") return new THREE.PlaneGeometry(2, 2, detail, detail);
      if (model === "cube") return new THREE.BoxGeometry(1.6, 1.6, 1.6, 8, 8, 8);
      if (model === "cylinder") return new THREE.CylinderGeometry(0.8, 0.8, 1.8, quality === "low" ? 24 : 48);
      return new THREE.SphereGeometry(1, detail, Math.round(detail / 2));
    }

    function loadTexture(url, colorSpace) {
      return new Promise((resolve) => {
        if (!url) {
          resolve(null);
          return;
        }
        if (url.isTexture) {
          try {
            url.wrapS = THREE.RepeatWrapping;
            url.wrapT = THREE.RepeatWrapping;
            if (!url.userData.keepSpace) url.colorSpace = colorSpace;
            url.needsUpdate = true;
          } catch (err) {
            resolve(null);
            return;
          }
          resolve(url);
          return;
        }
        let settled = false;
        const finish = (texture) => {
          if (settled) return;
          settled = true;
          resolve(texture);
        };
        const timer = setTimeout(() => finish(null), 20000);
        loader.load(
          url,
          (texture) => {
            clearTimeout(timer);
            try {
              texture.colorSpace = colorSpace;
              texture.wrapS = THREE.RepeatWrapping;
              texture.wrapT = THREE.RepeatWrapping;
            } catch (err) {
              finish(null);
              return;
            }
            finish(texture);
          },
          undefined,
          () => {
            clearTimeout(timer);
            finish(null);
          }
        );
      });
    }

    function applyRepeat(tilingX, tilingY) {
      for (const texture of Object.values(textures)) {
        if (!texture) continue;
        texture.repeat.set(tilingX, tilingY);
        texture.needsUpdate = true;
      }
    }

    function renderOnce() {
      syncSize(renderer.__quality || "full");
      renderer.render(scene, camera);
    }

    function loop() {
      frame = requestAnimationFrame(loop);
      renderOnce();
    }

    function setRunning(paused) {
      if (paused) {
        running = false;
        cancelAnimationFrame(frame);
        renderOnce();
        return;
      }
      if (running) return;
      running = true;
      loop();
    }

    function applyEnvironment(name) {
      const url = FASTHDR[name];
      if (!url) {
        envToken += 1;
        scene.environment = null;
        if (envTexture) envTexture.dispose();
        envTexture = null;
        envName = "";
        return Promise.resolve();
      }
      if (envName === name && envTexture) {
        scene.environment = envTexture;
        scene.background = envTexture;
        return Promise.resolve();
      }
      if (!ktx2) return Promise.reject(new Error("KTX2Loader 没有加载"));
      const token = ++envToken;
      return new Promise((resolve, reject) => {
        ktx2.load(url, (texture) => {
          if (token !== envToken) {
            texture.dispose();
            resolve();
            return;
          }
          texture.mapping = THREE.CubeUVReflectionMapping;
          if (envTexture) envTexture.dispose();
          envTexture = texture;
          envName = name;
          scene.environment = texture;
          scene.background = texture;
          resolve();
        }, undefined, () => reject(new Error("环境贴图加载失败")));
      });
    }

    async function update(config, maps) {
      try {
      renderer.__quality = config.quality;
      resize(config.quality);
      if (config.environment && FASTHDR[config.environment]) {
        renderer.toneMapping = THREE.ACESFilmicToneMapping;
        renderer.toneMappingExposure = config.exposure == null ? 1 : Number(config.exposure);
        await applyEnvironment(config.environment);
        scene.backgroundBlurriness = Number(config.background_blurriness) || 0;
        setLights("none");
      } else {
        renderer.toneMapping = THREE.NoToneMapping;
        await applyEnvironment("");
        scene.background = new THREE.Color(BACKGROUNDS[config.background] || BACKGROUNDS.dark);
        setLights(config.light);
      }
      const nextGeometry = makeGeometry(config.model, config.quality, Boolean(maps.Height));
      mesh.geometry.dispose();
      mesh.geometry = nextGeometry;
      if (nextGeometry.attributes.uv) {
        nextGeometry.setAttribute("uv2", nextGeometry.attributes.uv);
      }
      if (modelRoot) {
        orbit.remove(modelRoot);
        modelRoot = null;
      }
      mesh.visible = true;
      velocity.x = 0;
      velocity.y = 0;
      orbit.rotation.x = (Number(config.rotation_x) || 0) * Math.PI / 180;
      orbit.rotation.y = (Number(config.rotation_y) || 0) * Math.PI / 180;

      const view = config.channel_view || "combined";
      const use = (channel) => view === "combined" || view === channel;
      const dataSpace = THREE.NoColorSpace || THREE.LinearSRGBColorSpace;
      const loaded = {
        map: use("BaseColor") ? await loadTexture(maps.BaseColor, THREE.SRGBColorSpace) : null,
        normalMap: use("Normal") ? await loadTexture(maps.Normal, dataSpace) : null,
        roughnessMap: use("Roughness") ? await loadTexture(maps.Roughness, dataSpace) : null,
        metalnessMap: use("Metallic") ? await loadTexture(maps.Metallic, dataSpace) : null,
        aoMap: use("AO") ? await loadTexture(maps.AO, dataSpace) : null,
        displacementMap: use("Height") ? await loadTexture(maps.Height, dataSpace) : null,
      };
      for (const texture of Object.values(textures)) {
        if (texture && !texture.userData.external) texture.dispose();
      }
      Object.keys(textures).forEach((key) => delete textures[key]);
      Object.assign(textures, loaded);
      material.map = loaded.map;
      material.normalMap = loaded.normalMap;
      material.roughnessMap = loaded.roughnessMap;
      material.metalnessMap = loaded.metalnessMap;
      material.aoMap = loaded.aoMap;
      material.displacementMap = loaded.displacementMap;
      material.color.set(loaded.map ? 0xffffff : 0xcccccc);
      material.roughness = Number(config.roughness);
      material.metalness = Number(config.metallic);
      const normalStrength = Number(config.normal_strength) || 0;
      material.normalScale.set(normalStrength, config.normal_space === "gl" ? normalStrength : -normalStrength);
      const heightScale = Number(config.height_scale) || 0;
      material.displacementScale = heightScale;
      material.displacementBias = config.height_bias == null ? 0 : Number(config.height_bias);
      material.needsUpdate = true;
      applyRepeat(Number(config.uv_tiling_x) || 1, Number(config.uv_tiling_y) || 1);
      setRunning(Boolean(config.paused));
      canvas.dataset.pbr = "ready";
      canvas.dataset.env = envName;
      } catch (error) {
        canvas.dataset.pbr = error && error.message ? error.message : "error";
        throw error;
      }
    }

    function disposeObject(object) {
      object.traverse((child) => {
        if (child.geometry) child.geometry.dispose();
        const materials = child.material ? [].concat(child.material) : [];
        for (const item of materials) {
          for (const key of Object.keys(item)) {
            const value = item[key];
            if (value && value.isTexture) value.dispose();
          }
          item.dispose();
        }
      });
    }

    async function loadGlb(url, environment, options = {}) {
      renderer.__quality = "full";
      resize("full");
      renderer.toneMapping = THREE.ACESFilmicToneMapping;
      renderer.toneMappingExposure = 1;
      setLights("none");
      if (options.transparent) {
        scene.background = null;
        setLights("studio");
      } else if (environment) {
        try {
          await applyEnvironment(environment);
        } catch (error) {
          setLights("studio");
        }
      }
      if (!modelRoot) {
        if (!window.GLTFLoader) throw new Error("GLTFLoader 没有加载");
        const gltf = await new window.GLTFLoader().loadAsync(url);
        const root = gltf.scene || gltf.scenes[0];
        const box = new THREE.Box3().setFromObject(root);
        const size = box.getSize(new THREE.Vector3());
        const center = box.getCenter(new THREE.Vector3());
        const maxDim = Math.max(size.x, size.y, size.z) || 1;
        root.position.sub(center);
        root.scale.setScalar(1.7 / maxDim);
        mesh.visible = false;
        orbit.add(root);
        modelRoot = root;
        subject = orbit;
      }
      setRunning(false);
      renderOnce();
      canvas.dataset.tris = String(renderer.info.render.triangles || 0);
      canvas.dataset.pbr = "model";
    }

    function spinBy(dx, dy) {
      applyRotation(subject.rotation.x + dy, subject.rotation.y + dx);
    }

    function dispose() {
      active = false;
      cancelAnimationFrame(frame);
      if (inertiaFrame) cancelAnimationFrame(inertiaFrame);
      if (zoomFrame) cancelAnimationFrame(zoomFrame);
      if (envTexture) envTexture.dispose();
      if (ktx2) ktx2.dispose();
      material.dispose();
      mesh.geometry.dispose();
      if (modelRoot) disposeObject(modelRoot);
      renderer.dispose();
    }

    return { update, loadGlb, spinBy, dispose };
  }

  return { mount };
})();
window.PbrPreview = PbrPreview;
