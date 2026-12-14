import * as THREE from "/three-r186/build/three.module.js";
import { ACESFilmicToneMapping, CubeUVReflectionMapping, NoColorSpace, REVISION } from "/three-r186/build/three.core.js";
import { EXRLoader } from "/three-r186/examples/jsm/loaders/EXRLoader.js";
import { GLTFLoader } from "/three-r186/examples/jsm/loaders/GLTFLoader.js";
import { KTX2Loader } from "/three-r186/examples/jsm/loaders/KTX2Loader.js";

window.THREE = Object.assign({}, THREE, { ACESFilmicToneMapping, CubeUVReflectionMapping, NoColorSpace, REVISION });
window.EXRLoader = EXRLoader;
window.GLTFLoader = GLTFLoader;
window.KTX2Loader = KTX2Loader;
