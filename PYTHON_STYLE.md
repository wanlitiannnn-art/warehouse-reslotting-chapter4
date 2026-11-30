# Python 编码规范

本规范适用于本项目新增或修改的 Python 代码。以 PEP 8 为基础，
参考 Google Python Style Guide 组织模块和接口。文档字符串和类型注解分别遵循
PEP 257 和 PEP 484。参见 [PEP 8](https://peps.python.org/pep-0008/)、
[Google Python Style Guide](https://google.github.io/styleguide/pyguide.html)、
[PEP 257](https://peps.python.org/pep-0257/) 和 [PEP 484](https://peps.python.org/pep-0484/)。

- `src/` 存放章节入口和求解模块，按数据、搜索、路线与实验入口区分。
  `tools/` 存放算例生成和绘图工具，`practice/` 存放实践任务解析与复算代码。
- 使用 4 个空格缩进。模块、函数和变量用 `snake_case`，类用
  `CapWords`，模块级常量用 `UPPER_CASE`。导入按标准库、第三方库和项目模块分组。
- 模块、公共类和公共函数使用简洁的文档字符串，写明调用方需要知道的约束、
  副作用或返回结果。参数和返回值使用类型注解。
- 优先用函数和简单的数据类，复用已有的距离计算、模型与校验。
  算子注释说明仓储约束和计算理由。
- 求解核心使用标准库。数据生成和绘图模块使用 `tools/requirements.txt` 中的依赖。
