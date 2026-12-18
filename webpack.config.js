const path = require("path");
const MiniCssExtractPlugin = require("mini-css-extract-plugin");
const CssMinimizerPlugin = require("css-minimizer-webpack-plugin");

module.exports = {
  entry: {
    main: "./frontend/src/index.js",
    // Bootstrap tabs and tables, loaded only by the Classifiche page.
    classifiche: "./frontend/src/classifiche.js",
  },
  output: {
    path: path.resolve(__dirname, "core/static/core"),
    filename: "[name].js",
    clean: true,
  },
  module: {
    rules: [
      {
        test: /\.css$/,
        use: [MiniCssExtractPlugin.loader, "css-loader", "postcss-loader"],
      },
      {
        test: /\.scss$/,
        use: [
          MiniCssExtractPlugin.loader,
          "css-loader",
          // Bootstrap 5 still uses Sass features that are deprecated; silence its warnings.
          {
            loader: "sass-loader",
            options: { sassOptions: { quietDeps: true, silenceDeprecations: ["import"] } },
          },
        ],
      },
    ],
  },
  plugins: [new MiniCssExtractPlugin({ filename: "[name].css" })],
  optimization: { minimizer: ["...", new CssMinimizerPlugin()] },
  performance: { hints: false },
};
