<script setup lang="ts">
// 数字人形象页：编辑皮套、音色、语速和讲解风格，并持久化到 SQLite。
import { ElMessage } from "element-plus";
import { reactive, ref } from "vue";
import { getAvatar, saveAvatar } from "../api";
import { usePageRefresh } from "../refresh";
import type { AvatarProfile } from "../types";

const props = defineProps<{ moduleKey: string }>();

const loading = ref(true);
const saving = ref(false);
const source = ref("sample");
const profile = reactive<AvatarProfile>({
  name: "灵山小向导",
  skin_id: "deepfish",
  model_url: "/live2d-models/deepfish/deepfish.model3.json",
  preview_url: null,
  voice_id: "Tina",
  voice_speed: 1,
  speech_style: "story",
  ui_theme: "zen_cyan",
  license_note: "DeepFish 大肥鱼 · 神宫凉子 · CC BY-NC-SA 4.0；仅课程演示，不可二次分发",
  published: false
});

const skins = [
  {
    id: "deepfish",
    name: "DeepFish 大肥鱼",
    modelUrl: "/live2d-models/deepfish/deepfish.model3.json",
    note: "神宫凉子 · CC BY-NC-SA 4.0；仅课程演示，不可二次分发"
  }
];

function chooseSkin(skinId: string) {
  const skin = skins.find((item) => item.id === skinId);
  if (!skin) return;
  profile.skin_id = skin.id;
  profile.model_url = skin.modelUrl;
  profile.license_note = skin.note;
}

async function save() {
  // 保存形象记录；不会自动改写数字人实际运行的 conf.yaml。
  saving.value = true;
  try {
    const response = await saveAvatar(profile);
    Object.assign(profile, response.profile);
    ElMessage.success("形象配置已保存");
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "保存失败");
  } finally {
    saving.value = false;
  }
}

async function load() {
  // 读取当前形象配置；首次进入与右上角刷新走同一条路径。
  loading.value = true;
  try {
    const response = await getAvatar();
    source.value = response.source;
    Object.assign(profile, response.profile);
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "加载形象失败");
  } finally {
    loading.value = false;
  }
}

usePageRefresh(() => props.moduleKey, load);
</script>

<template>
  <div v-loading="loading" class="page-stack">
    <div class="source-line">
      <el-tag :type="source === 'sample' ? 'warning' : 'success'" effect="plain">
        {{ source === "sample" ? "样例数据" : "本地持久化" }}
      </el-tag>
      <span>形象配置写入 SQLite；实际数字人皮套由 digital-human/conf.yaml 控制。</span>
    </div>

    <div class="content-grid avatar-grid">
      <el-card shadow="never" class="panel preview-card">
        <div class="preview-stage">
          <div class="preview-glow" />
          <div class="preview-figure">
            <span>{{ profile.name.slice(0, 1) }}</span>
          </div>
          <el-tag :type="profile.published ? 'success' : 'info'">
            {{ profile.published ? "已发布" : "草稿" }}
          </el-tag>
        </div>
        <h3>{{ profile.name }}</h3>
        <p>{{ profile.license_note || "请补充皮套授权说明" }}</p>
        <p class="mono">{{ profile.model_url }}</p>
      </el-card>

      <el-card shadow="never" class="panel">
        <template #header>
          <div>
            <h3>形象与讲解配置</h3>
            <p>只配置开源/免费授权 Live2D 皮套、音色和讲解风格，不含服装系统。</p>
          </div>
        </template>

        <el-form label-position="top">
          <el-form-item label="向导名称">
            <el-input v-model="profile.name" maxlength="50" />
          </el-form-item>
          <el-form-item label="Live2D 皮套">
            <div class="skin-grid">
              <button
                v-for="skin in skins"
                :key="skin.id"
                type="button"
                :class="['skin-option', { active: profile.skin_id === skin.id }]"
                @click="chooseSkin(skin.id)"
              >
                <strong>{{ skin.name }}</strong>
                <small>{{ skin.note }}</small>
              </button>
            </div>
          </el-form-item>
          <el-form-item label="模型地址">
            <el-input v-model="profile.model_url" />
          </el-form-item>
          <div class="form-row">
            <el-form-item label="Qwen3-Omni 音色">
              <el-select v-model="profile.voice_id" style="width: 100%">
                <el-option label="Tina（女声）" value="Tina" />
                <el-option label="Ethan（男声）" value="Ethan" />
                <el-option label="Cherry（活泼女声）" value="Cherry" />
              </el-select>
            </el-form-item>
            <el-form-item label="语速">
              <el-slider
                v-model="profile.voice_speed"
                :min="0.5"
                :max="2"
                :step="0.05"
                show-input
              />
            </el-form-item>
          </div>
          <div class="form-row">
            <el-form-item label="讲解风格">
              <el-select v-model="profile.speech_style" style="width: 100%">
                <el-option label="故事型" value="story" />
                <el-option label="精炼型" value="concise" />
                <el-option label="亲子型" value="family" />
                <el-option label="学术型" value="academic" />
              </el-select>
            </el-form-item>
            <el-form-item label="发布状态">
              <el-switch
                v-model="profile.published"
                active-text="发布为默认向导"
                inactive-text="保存草稿"
              />
            </el-form-item>
          </div>
          <el-form-item label="授权说明">
            <el-input
              v-model="profile.license_note"
              type="textarea"
              :rows="2"
            />
          </el-form-item>
          <el-button type="primary" :loading="saving" @click="save">
            保存形象配置
          </el-button>
        </el-form>
      </el-card>
    </div>

    <el-alert
      type="info"
      show-icon
      :closable="false"
      title="服装/换装管理不在本期范围"
      description="赛题中的服装要求由 Live2D 皮套外观承接；后台只做皮套切换和讲解配置。"
    />
  </div>
</template>
