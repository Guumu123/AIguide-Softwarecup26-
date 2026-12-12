<script setup lang="ts">
// 知识库管理页：加载文档/FAQ、执行检索测试、上传和删除知识资料。
import { ElMessage, ElMessageBox } from "element-plus";
import { ref } from "vue";
import {
  deleteFaq,
  deleteKnowledge,
  getKnowledge,
  retrieveKnowledge,
  saveFaq,
  uploadKnowledge
} from "../api";
import { usePageRefresh } from "../refresh";
import type { KnowledgeData } from "../types";

const props = defineProps<{ moduleKey: string }>();

const data = ref<KnowledgeData>();
const loading = ref(true);
const query = ref("灵山大佛有多高？");
const retrieving = ref(false);
const results = ref<
  Array<{ content: string; score?: number | null; source?: string | null }>
>([]);
const resultSource = ref("");
const fileInput = ref<HTMLInputElement>();
const uploading = ref(false);
const faqDialog = ref(false);
const faqSaving = ref(false);
const editingFaqId = ref<string>();
const faqForm = ref({
  question: "",
  answer: "",
  category: "景点事实",
  priority: 10,
  enabled: true
});

async function load() {
  // 刷新知识库总览，包含 Dify 绑定状态、文档列表和 FAQ。
  loading.value = true;
  try {
    data.value = await getKnowledge();
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "加载知识库失败");
  } finally {
    loading.value = false;
  }
}

async function runRetrieve() {
  // 执行 Top-K 检索测试，并展示本次实际使用的检索来源。
  if (!query.value.trim()) return;
  retrieving.value = true;
  try {
    const response = await retrieveKnowledge(query.value, 4);
    results.value = response.items;
    resultSource.value = response.source;
    ElMessage.success(
      response.source === "dify"
        ? "Dify 检索完成"
        : response.source === "local"
          ? "已返回本地知识检索结果"
          : "已返回样例检索结果"
    );
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "检索失败");
  } finally {
    retrieving.value = false;
  }
}

function chooseFile() {
  fileInput.value?.click();
}

async function onFileSelected(event: Event) {
  // 选择文件后立即上传；后端会先保存本地索引，再尝试提交 Dify。
  const input = event.target as HTMLInputElement;
  const file = input.files?.[0];
  input.value = "";
  if (!file) return;
  uploading.value = true;
  try {
    const response = await uploadKnowledge(file);
    ElMessage.success(response.message);
    if (response.warning) ElMessage.warning(response.warning);
    await load();
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "上传失败");
  } finally {
    uploading.value = false;
  }
}

async function removeDocument(documentId: string, filename: string) {
  // 删除前二次确认；样例文档不允许删除。
  if (data.value?.source === "sample") {
    ElMessage.warning("样例文档不可删除；配置 Dify 后将操作真实文档。");
    return;
  }
  try {
    await ElMessageBox.confirm(
      `确认删除“${filename}”？该操作会同时删除 Dify 中的文档和向量片段。`,
      "删除知识文档",
      { type: "warning", confirmButtonText: "删除", cancelButtonText: "取消" }
    );
    await deleteKnowledge(documentId);
    ElMessage.success("文档已删除");
    await load();
  } catch (error) {
    if (error === "cancel" || error === "close") return;
    ElMessage.error(error instanceof Error ? error.message : "删除失败");
  }
}

function reindexDocument() {
  ElMessage.info(
    "重索引需要通过 Dify 文档更新接口重新提交文件；当前版本先保留入口。"
  );
}

function openFaq(row?: KnowledgeData["faqs"][number]) {
  // 打开新增/编辑 FAQ 弹窗；只有数字 ID 的本地 FAQ 可编辑。
  editingFaqId.value =
    row && /^\d+$/.test(row.id) ? row.id : undefined;
  faqForm.value = {
    question: row?.question || "",
    answer: row?.answer || "",
    category: row?.category || "景点事实",
    priority: row?.priority ?? 10,
    enabled: row?.enabled ?? true
  };
  faqDialog.value = true;
}

async function commitFaq() {
  // 校验必填项后保存 FAQ，并刷新列表。
  if (!faqForm.value.question.trim() || !faqForm.value.answer.trim()) {
    ElMessage.warning("请填写问题和标准答案");
    return;
  }
  faqSaving.value = true;
  try {
    await saveFaq(faqForm.value, editingFaqId.value);
    ElMessage.success("FAQ 已保存到本地知识库");
    faqDialog.value = false;
    await load();
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "保存 FAQ 失败");
  } finally {
    faqSaving.value = false;
  }
}

async function removeFaq(row: KnowledgeData["faqs"][number]) {
  if (!/^\d+$/.test(row.id)) {
    ElMessage.warning("样例 FAQ 不可删除，可新增本地 FAQ 覆盖同类问题。");
    return;
  }
  try {
    await ElMessageBox.confirm(`确认删除“${row.question}”？`, "删除 FAQ", {
      type: "warning",
      confirmButtonText: "删除",
      cancelButtonText: "取消"
    });
    await deleteFaq(row.id);
    ElMessage.success("FAQ 已删除");
    await load();
  } catch (error) {
    if (error === "cancel" || error === "close") return;
    ElMessage.error(error instanceof Error ? error.message : "删除 FAQ 失败");
  }
}

usePageRefresh(() => props.moduleKey, load);
</script>

<template>
  <div v-loading="loading" class="page-stack">
    <el-alert
      v-if="data?.warning"
      :title="data.warning"
      type="warning"
      show-icon
      :closable="false"
    />
    <div v-if="data" class="knowledge-hero">
      <div>
        <div class="source-line">
          <el-tag
            :type="data.source === 'sample' ? 'warning' : 'success'"
            effect="plain"
          >
            {{ data.source === "sample" ? "样例数据" : data.source }}
          </el-tag>
          <el-tag
            :type="data.binding.configured ? 'success' : 'info'"
            effect="plain"
          >
            {{ data.binding.configured ? "Dify 已配置" : "Dify 未配置" }}
          </el-tag>
          <el-tag v-if="data.binding.local_mode" type="info" effect="plain">
            本地关键词检索
          </el-tag>
        </div>
        <h3>{{ data.scenic_area }} · {{ data.binding.dataset_name }}</h3>
        <p>
          Dataset：{{ data.binding.dataset_id }} · 平台：{{ data.binding.provider }}
        </p>
      </div>
      <div class="hero-actions">
        <el-button @click="runRetrieve">检索测试</el-button>
        <el-button
          type="primary"
          :loading="uploading"
          @click="chooseFile"
        >
          上传文档
        </el-button>
        <input
          ref="fileInput"
          class="hidden-input"
          type="file"
          accept=".pdf,.docx,.txt,.md,.csv,.xlsx"
          @change="onFileSelected"
        />
      </div>
    </div>

    <div class="content-grid">
      <el-card shadow="never" class="panel span-2">
        <template #header>
          <div class="panel-head">
            <div>
              <h3>知识文档</h3>
              <p>解析、分块、索引状态与来源文件</p>
            </div>
            <el-button @click="load">刷新</el-button>
          </div>
        </template>
        <el-table :data="data?.documents || []" style="width: 100%">
          <el-table-column prop="filename" label="文件名" min-width="230" />
          <el-table-column prop="doc_type" label="类型" width="110" />
          <el-table-column prop="status" label="状态" width="120">
            <template #default="{ row }">
              <el-tag
                :type="['processed', 'indexed_local', 'dify_submitted'].includes(row.status) ? 'success' : 'warning'"
                effect="plain"
              >
                {{ row.status }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="chunk_count" label="分块" width="80" />
          <el-table-column prop="updated_at" label="更新时间" width="190" />
          <el-table-column label="操作" width="150">
            <template #default="{ row }">
              <el-button link type="primary" @click="reindexDocument">重索引</el-button>
              <el-button
                link
                type="danger"
                @click="removeDocument(row.id, row.filename)"
              >
                删除
              </el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-card>

      <el-card shadow="never" class="panel">
        <template #header>
          <h3>检索测试</h3>
        </template>
        <el-input
          v-model="query"
          type="textarea"
          :rows="3"
          placeholder="输入游客问题，检查召回片段和引用来源"
        />
        <el-button
          type="primary"
          class="full-button"
          :loading="retrieving"
          @click="runRetrieve"
        >
          执行 Top-4 检索
        </el-button>
        <div v-if="results.length" class="retrieve-results">
          <div class="source-line">
            <el-tag effect="plain">
              {{
                resultSource === "dify"
                  ? "Dify 实时结果"
                  : resultSource === "local"
                    ? "本地知识结果"
                    : "样例结果"
              }}
            </el-tag>
          </div>
          <article v-for="(item, index) in results" :key="index">
            <strong>{{ item.source || `片段 ${index + 1}` }}</strong>
            <span>{{ item.score == null ? "—" : item.score.toFixed(2) }}</span>
            <p>{{ item.content }}</p>
          </article>
        </div>
      </el-card>
    </div>

    <el-card shadow="never" class="panel">
      <template #header>
        <div class="panel-head">
          <div>
            <h3>高频 FAQ</h3>
            <p>本地维护的问题与标准答案，会参与知识检索</p>
          </div>
          <el-button type="primary" plain @click="openFaq()">新增 FAQ</el-button>
        </div>
      </template>
      <el-table :data="data?.faqs || []">
        <el-table-column prop="question" label="问题" min-width="300" />
        <el-table-column prop="category" label="分类" width="140" />
        <el-table-column prop="hits" label="命中次数" width="110" />
        <el-table-column label="操作" width="150">
          <template #default="{ row }">
            <el-button link type="primary" @click="openFaq(row)">编辑</el-button>
            <el-button link type="danger" @click="removeFaq(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-dialog
      v-model="faqDialog"
      :title="editingFaqId ? '编辑 FAQ' : '新增 FAQ'"
      width="640px"
    >
      <el-form label-position="top">
        <el-form-item label="游客问题">
          <el-input v-model="faqForm.question" maxlength="500" />
        </el-form-item>
        <el-form-item label="标准答案">
          <el-input
            v-model="faqForm.answer"
            type="textarea"
            :rows="5"
            maxlength="5000"
          />
        </el-form-item>
        <div class="form-row">
          <el-form-item label="分类">
            <el-select v-model="faqForm.category" style="width: 100%">
              <el-option label="景点事实" value="景点事实" />
              <el-option label="表演信息" value="表演信息" />
              <el-option label="路线建议" value="路线建议" />
              <el-option label="票价与开放" value="票价与开放" />
              <el-option label="文化讲解" value="文化讲解" />
            </el-select>
          </el-form-item>
          <el-form-item label="检索优先级">
            <el-input-number v-model="faqForm.priority" :min="0" :max="100" />
          </el-form-item>
          <el-form-item label="启用">
            <el-switch v-model="faqForm.enabled" />
          </el-form-item>
        </div>
      </el-form>
      <template #footer>
        <el-button @click="faqDialog = false">取消</el-button>
        <el-button type="primary" :loading="faqSaving" @click="commitFaq">
          保存
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>
