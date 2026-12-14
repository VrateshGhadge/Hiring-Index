import tseslint from 'typescript-eslint'

export default tseslint.config(
  { ignores: ['dist', 'design', 'public'] },
  ...tseslint.configs.recommended,
  { rules: { '@typescript-eslint/no-unused-vars': ['error', {varsIgnorePattern:'^_', argsIgnorePattern:'^_'}] } },
)
