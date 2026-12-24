# Garment vocabulary

Pendulum uses an English subset of two sources. No public dataset images,
image records, segmentation masks, or third-party software are included.

* [Shopify Product Taxonomy v2026-08](https://github.com/Shopify/product-taxonomy/blob/v2026-08/dist/en/categories.txt)
  © Shopify, MIT (see SHOPIFY-LICENSE). SHA-256 of categories.txt
  `152b2fbaf5e203dfe101940bb66d73c9ea1ec1cee8fac12802488bc1e16e35a7`.
  Category keys are the suffix of gid://shopify/TaxonomyCategory/.
* [Fashionpedia](https://fashionpedia.github.io/home/index.html), Fashionpedia Consortium,
  iMaterialist Fashion Competition group, Jia et al., *Fashionpedia: Ontology,
  Segmentation, and an Attribute Localization Dataset*, ECCV 2020.
  [Ontology terms](https://fashionpedia.github.io/home/data_license.html)
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
  [Validation annotations 2020, version 1.0](https://s3.amazonaws.com/ifashionist-dataset/annotations/instances_attributes_val2020.json)
  SHA-256 `f831f415edad12d52acde8b138fe7ebd1592b57bf0dcd6a3b63ba8cabd208223`.
  Category IDs and attribute IDs have separate namespaces.

vocabulary.json retains selected Shopify paths and Fashionpedia names keyed
by original IDs. To check, hash the files above, then compare keys against
the text before and after " : " in categories.txt and id/name in the
categories and attributes arrays of the validation JSON. Pendulum authored
the crosswalk, aliases, feature groups, additional terms and ranking rules in
fashion_rules.py. Mappings are approximate, sometimes to a broader parent.
Classifications are text inferences, independent of the source organizations.
