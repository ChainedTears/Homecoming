/* Runs a compute program through RADV's native path (RADV_NATIVE_DIR) and
 * checks it against the CPU. usage: harness STUB.spv WAVE GROUPS
 * The stub's SPIR-V names the program (OpModuleProcessed "radv.native:<key>").
 * The program is the RDNA 2 test kernel (run.sh) rewritten for RDNA 3.5:
 * user SGPRs s[0:1] a table of two buffer descriptors (input, output) that
 * vkGetDescriptorEXT made, s2 a float constant. */
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <vulkan/vulkan.h>

#define CHECK(x)                                                                                             \
   do {                                                                                                      \
      VkResult r_ = (x);                                                                                     \
      if (r_ != VK_SUCCESS) {                                                                                \
         fprintf(stderr, "%s: %d\n", #x, r_);                                                               \
         exit(1);                                                                                            \
      }                                                                                                      \
   } while (0)

static VkDevice dev;
static VkPhysicalDevice phys;

typedef struct {
   VkBuffer buf;
   VkDeviceMemory mem;
   void *map;
   VkDeviceAddress va;
} Buffer;

static Buffer make_buffer(VkDeviceSize size)
{
   Buffer b;
   VkBufferCreateInfo bi = {VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO, NULL, 0, size,
                            VK_BUFFER_USAGE_STORAGE_BUFFER_BIT | VK_BUFFER_USAGE_SHADER_DEVICE_ADDRESS_BIT};
   CHECK(vkCreateBuffer(dev, &bi, NULL, &b.buf));
   VkMemoryRequirements req;
   vkGetBufferMemoryRequirements(dev, b.buf, &req);
   VkPhysicalDeviceMemoryProperties mp;
   vkGetPhysicalDeviceMemoryProperties(phys, &mp);
   uint32_t type = 0;
   for (uint32_t i = 0; i < mp.memoryTypeCount; i++) {
      VkMemoryPropertyFlags want = VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT;
      if ((req.memoryTypeBits & (1u << i)) && (mp.memoryTypes[i].propertyFlags & want) == want) {
         type = i;
         break;
      }
   }
   VkMemoryAllocateFlagsInfo fi = {VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_FLAGS_INFO, NULL,
                                   VK_MEMORY_ALLOCATE_DEVICE_ADDRESS_BIT, 0};
   VkMemoryAllocateInfo ai = {VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO, &fi, req.size, type};
   CHECK(vkAllocateMemory(dev, &ai, NULL, &b.mem));
   CHECK(vkBindBufferMemory(dev, b.buf, b.mem, 0));
   CHECK(vkMapMemory(dev, b.mem, 0, VK_WHOLE_SIZE, 0, &b.map));
   VkBufferDeviceAddressInfo da = {VK_STRUCTURE_TYPE_BUFFER_DEVICE_ADDRESS_INFO, NULL, b.buf};
   b.va = vkGetBufferDeviceAddress(dev, &da);
   return b;
}

static void *read_file(const char *path, size_t *size)
{
   FILE *f = fopen(path, "rb");
   if (!f) {
      perror(path);
      exit(1);
   }
   fseek(f, 0, SEEK_END);
   *size = ftell(f);
   fseek(f, 0, SEEK_SET);
   void *d = malloc(*size);
   if (fread(d, 1, *size, f) != *size)
      exit(1);
   fclose(f);
   return d;
}

static float bits_f(uint32_t u) { float f; memcpy(&f, &u, 4); return f; }
static uint32_t f_bits(float f) { uint32_t u; memcpy(&u, &f, 4); return u; }

int main(int argc, char **argv)
{
   if (argc < 4) {
      fprintf(stderr, "usage: harness STUB.spv WAVE GROUPS\n");
      return 2;
   }
   const uint32_t wave = atoi(argv[2]), groups = atoi(argv[3]), n = groups * 64;
   const float constant = 0.375f;

   VkApplicationInfo app = {VK_STRUCTURE_TYPE_APPLICATION_INFO, NULL, "native-cs", 1, NULL, 0, VK_API_VERSION_1_3};
   VkInstanceCreateInfo ii = {VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO, NULL, 0, &app};
   VkInstance inst;
   CHECK(vkCreateInstance(&ii, NULL, &inst));
   uint32_t count = 1;
   vkEnumeratePhysicalDevices(inst, &count, &phys);
   VkPhysicalDeviceDescriptorBufferPropertiesEXT dbp = {
      VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_DESCRIPTOR_BUFFER_PROPERTIES_EXT};
   VkPhysicalDeviceProperties2 props = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2, &dbp};
   vkGetPhysicalDeviceProperties2(phys, &props);
   printf("device: %s\n", props.properties.deviceName);

   VkPhysicalDeviceDescriptorBufferFeaturesEXT dbf = {
      VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_DESCRIPTOR_BUFFER_FEATURES_EXT, NULL, VK_TRUE};
   VkPhysicalDeviceVulkan13Features f13 = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_3_FEATURES, &dbf};
   f13.subgroupSizeControl = VK_TRUE;
   f13.computeFullSubgroups = VK_TRUE;
   VkPhysicalDeviceVulkan12Features f12 = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_2_FEATURES, &f13};
   f12.bufferDeviceAddress = VK_TRUE;
   float prio = 1;
   VkDeviceQueueCreateInfo qi = {VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO, NULL, 0, 0, 1, &prio};
   const char *ext[] = {VK_EXT_DESCRIPTOR_BUFFER_EXTENSION_NAME};
   VkDeviceCreateInfo di = {VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO, &f12, 0, 1, &qi, 0, NULL, 1, ext};
   CHECK(vkCreateDevice(phys, &di, NULL, &dev));
   VkQueue queue;
   vkGetDeviceQueue(dev, 0, 0, &queue);
   PFN_vkGetDescriptorEXT get_descriptor = (PFN_vkGetDescriptorEXT)vkGetDeviceProcAddr(dev, "vkGetDescriptorEXT");

   Buffer in = make_buffer(n * 4), out = make_buffer(n * 16), table = make_buffer(256), ud = make_buffer(256);
   uint32_t *x = in.map;
   for (uint32_t i = 0; i < n; i++)
      x[i] = (i * 2654435761u) ^ (i >> 3);
   memset(out.map, 0xcd, n * 16);
   const size_t dsize = dbp.storageBufferDescriptorSize;
   Buffer *bufs[2] = {&in, &out};
   VkDeviceSize ranges[2] = {n * 4, n * 16};
   for (int k = 0; k < 2; k++) {
      VkDescriptorAddressInfoEXT ai = {VK_STRUCTURE_TYPE_DESCRIPTOR_ADDRESS_INFO_EXT, NULL, bufs[k]->va, ranges[k],
                                       VK_FORMAT_UNDEFINED};
      VkDescriptorGetInfoEXT gi = {VK_STRUCTURE_TYPE_DESCRIPTOR_GET_INFO_EXT, NULL,
                                   VK_DESCRIPTOR_TYPE_STORAGE_BUFFER};
      gi.data.pStorageBuffer = &ai;
      get_descriptor(dev, &gi, dsize, (uint8_t *)table.map + 16 * k);
      const uint32_t *w = (const uint32_t *)((uint8_t *)table.map + 16 * k);
      printf("descriptor %d (%zu bytes from the driver): %08x %08x %08x %08x\n", k, dsize, w[0], w[1], w[2], w[3]);
   }
   uint32_t *u = ud.map;
   u[0] = (uint32_t)table.va;
   u[1] = (uint32_t)(table.va >> 32);
   u[2] = f_bits(constant);

   size_t spv_size;
   void *spv = read_file(argv[1], &spv_size);
   VkShaderModuleCreateInfo mi = {VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO, NULL, 0, spv_size, spv};
   VkShaderModule module;
   CHECK(vkCreateShaderModule(dev, &mi, NULL, &module));
   VkPushConstantRange pr = {VK_SHADER_STAGE_COMPUTE_BIT, 0, 8};
   VkPipelineLayoutCreateInfo li = {VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO, NULL, 0, 0, NULL, 1, &pr};
   VkPipelineLayout layout;
   CHECK(vkCreatePipelineLayout(dev, &li, NULL, &layout));
   VkPipelineShaderStageRequiredSubgroupSizeCreateInfo rs = {
      VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_REQUIRED_SUBGROUP_SIZE_CREATE_INFO, NULL, wave};
   VkComputePipelineCreateInfo ci = {VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO};
   ci.stage = (VkPipelineShaderStageCreateInfo){VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, &rs,
                                                VK_PIPELINE_SHADER_STAGE_CREATE_REQUIRE_FULL_SUBGROUPS_BIT,
                                                VK_SHADER_STAGE_COMPUTE_BIT, module, "main"};
   ci.layout = layout;
   VkPipeline pipe;
   CHECK(vkCreateComputePipelines(dev, VK_NULL_HANDLE, 1, &ci, NULL, &pipe));

   VkQueryPoolCreateInfo qpi = {VK_STRUCTURE_TYPE_QUERY_POOL_CREATE_INFO, NULL, 0, VK_QUERY_TYPE_TIMESTAMP, 2};
   VkQueryPool qp;
   CHECK(vkCreateQueryPool(dev, &qpi, NULL, &qp));
   VkCommandPoolCreateInfo cpi = {VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO, NULL, 0, 0};
   VkCommandPool pool;
   CHECK(vkCreateCommandPool(dev, &cpi, NULL, &pool));
   VkCommandBufferAllocateInfo cai = {VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO, NULL, pool,
                                      VK_COMMAND_BUFFER_LEVEL_PRIMARY, 1};
   VkCommandBuffer cmd;
   CHECK(vkAllocateCommandBuffers(dev, &cai, &cmd));
   VkCommandBufferBeginInfo bi = {VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
   CHECK(vkBeginCommandBuffer(cmd, &bi));
   vkCmdResetQueryPool(cmd, qp, 0, 2);
   vkCmdBindPipeline(cmd, VK_PIPELINE_BIND_POINT_COMPUTE, pipe);
   vkCmdPushConstants(cmd, layout, VK_SHADER_STAGE_COMPUTE_BIT, 0, 8, &ud.va);
   vkCmdWriteTimestamp(cmd, VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT, qp, 0);
   vkCmdDispatch(cmd, groups, 1, 1);
   vkCmdWriteTimestamp(cmd, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, qp, 1);
   CHECK(vkEndCommandBuffer(cmd));
   VkSubmitInfo si = {VK_STRUCTURE_TYPE_SUBMIT_INFO, NULL, 0, NULL, NULL, 1, &cmd};
   CHECK(vkQueueSubmit(queue, 1, &si, VK_NULL_HANDLE));
   CHECK(vkQueueWaitIdle(queue));
   uint64_t ts[2];
   CHECK(vkGetQueryPoolResults(dev, qp, 0, 2, sizeof(ts), ts, 8, VK_QUERY_RESULT_64_BIT | VK_QUERY_RESULT_WAIT_BIT));

   const uint32_t *o = out.map;
   const char *dump = getenv("HARNESS_DUMP");
   if (dump) {
      FILE *d = fopen(dump, "wb");
      fwrite(o, 16, n, d);
      fclose(d);
      printf("wave%u, %u threads: dumped\n", wave, n);
      return 0;
   }
   uint32_t bad = 0;
   for (uint32_t i = 0; i < n; i++) {
      const uint32_t t = i % 64, xi = x[i];
      float v6 = (float)((xi >> 8) & 0xff);
      volatile float m = constant * v6;
      float v7 = m + 1.5f;
      volatile float m2 = v6 * v7;
      float v8 = m2 + 0.5f;
      uint32_t v9 = (xi & 0xffff) | ((((xi & 0xff) + i) & 0xffff) << 16);
      if (t < 20) {
         volatile float m3 = v8 * v6;
         v8 = m3 + 2.0f;
         v7 = v6;
      }
      const uint32_t want[4] = {f_bits(v6), f_bits(v7), f_bits(v8), v9};
      if (memcmp(want, &o[4 * i], 16)) {
         if (bad < 5)
            printf("thread %u: got %08x %08x %08x %08x want %08x %08x %08x %08x\n", i, o[4 * i], o[4 * i + 1],
                   o[4 * i + 2], o[4 * i + 3], want[0], want[1], want[2], want[3]);
         bad++;
      }
   }
   printf("wave%u, %u threads: %u wrong; GPU time %.3f us\n", wave, n, bad,
          (ts[1] - ts[0]) * props.properties.limits.timestampPeriod / 1000.0);
   (void)bits_f;
   return bad != 0;
}
