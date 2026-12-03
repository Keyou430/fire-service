// 仅供消防分包的关闭配置示例；合并到宿主现有 Config，不覆盖其他业务配置。
const Config = { fire: { baseURL: '', sessionExchange: '' } };
module.exports = { Config };

// 默认仅输出消防 warn/error；开发者可在调试代码中调用 utils/fireLog.js 的 setFireLogLevel('debug')。
// 不在正式包自动启用调试面板，不自动上传诊断日志。
