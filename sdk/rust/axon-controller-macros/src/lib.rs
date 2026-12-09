//! `#[axon::controller]` —— 给一个 `impl` 块生成 `axon_controller::Server` 实现。

use proc_macro::TokenStream;
use quote::quote;
use syn::{parse_macro_input, FnArg, ImplItem, ItemImpl, LitStr, Pat, ReturnType, Type};

struct Method {
    name: String,
    ident: syn::Ident,
    params: Vec<(syn::Ident, Type)>,
    returns_result: bool,
    get: Option<String>,
    set: Option<String>,
}

#[proc_macro_attribute]
pub fn controller(_attr: TokenStream, item: TokenStream) -> TokenStream {
    let mut input = parse_macro_input!(item as ItemImpl);
    let self_ty = input.self_ty.clone();

    let mut methods: Vec<Method> = Vec::new();
    for item in &input.items {
        let ImplItem::Fn(method) = item else { continue };
        let mut name = method.sig.ident.to_string();
        let mut get = None;
        let mut set = None;
        let mut annotated = false;
        for attr in &method.attrs {
            if !attr.path().is_ident("axon") {
                continue;
            }
            annotated = true;
            let _ = attr.parse_nested_meta(|meta| {
                if meta.path.is_ident("name") {
                    let value: LitStr = meta.value()?.parse()?;
                    name = value.value();
                } else if meta.path.is_ident("get") {
                    let value: LitStr = meta.value()?.parse()?;
                    get = Some(value.value());
                } else if meta.path.is_ident("set") {
                    let value: LitStr = meta.value()?.parse()?;
                    set = Some(value.value());
                }
                Ok(())
            });
        }
        if !annotated {
            continue;
        }
        let mut params = Vec::new();
        for arg in &method.sig.inputs {
            if let FnArg::Typed(pat_type) = arg {
                if let Pat::Ident(pat) = &*pat_type.pat {
                    params.push((pat.ident.clone(), (*pat_type.ty).clone()));
                }
            }
        }
        let returns_result = match &method.sig.output {
            ReturnType::Type(_, ty) => match &**ty {
                Type::Path(path) => path
                    .path
                    .segments
                    .last()
                    .map(|segment| segment.ident == "Result")
                    .unwrap_or(false),
                _ => false,
            },
            ReturnType::Default => false,
        };
        methods.push(Method {
            name,
            ident: method.sig.ident.clone(),
            params,
            returns_result,
            get,
            set,
        });
    }

    for item in &mut input.items {
        if let ImplItem::Fn(method) = item {
            method.attrs.retain(|attr| !attr.path().is_ident("axon"));
        }
    }

    let call_arms: Vec<proc_macro2::TokenStream> =
        methods
            .iter()
            .map(|method| {
                let name_lit = syn::LitStr::new(&method.name, proc_macro2::Span::call_site());
                let ident = &method.ident;
                let bindings = method.params.iter().enumerate().map(|(index, (param, ty))| {
                let param_name = param.to_string();
                quote! {
                    let #param: #ty = axon_controller::arg(args, kwargs, #index, #param_name)?;
                }
            });
                let args = method.params.iter().map(|(param, _)| param);
                let invoke = if method.returns_result {
                    quote! {
                        match self.#ident(#(#args),*) {
                            Ok(value) => axon_controller::to_value(value),
                            Err(error) => Err(error),
                        }
                    }
                } else {
                    quote! {
                        let out = self.#ident(#(#args),*);
                        axon_controller::to_value(out)
                    }
                };
                quote! {
                    #name_lit => {
                        #(#bindings)*
                        #invoke
                    }
                }
            })
            .collect();

    let get_arms: Vec<proc_macro2::TokenStream> = methods
        .iter()
        .filter_map(|method| {
            let prop = method.get.as_ref()?;
            let ident = &method.ident;
            Some(quote! {
                #prop => axon_controller::to_value(self.#ident()),
            })
        })
        .collect();

    let set_arms: Vec<proc_macro2::TokenStream> = methods
        .iter()
        .filter_map(|method| {
            let prop = method.set.as_ref()?;
            let ident = &method.ident;
            let ty = method.params.first().map(|(_, ty)| ty)?;
            Some(quote! {
                #prop => {
                    let value: #ty = serde_json::from_value(value.clone())
                        .map_err(|error| axon_controller::protocol_error("bad_argument", &error.to_string()))?;
                    self.#ident(value);
                    Ok(serde_json::Value::Null)
                }
            })
        })
        .collect();

    let method_names: Vec<String> = methods
        .iter()
        .filter(|method| method.get.is_none() && method.set.is_none())
        .map(|method| method.name.clone())
        .collect();
    let props: Vec<String> = {
        let mut names = Vec::new();
        for method in &methods {
            if let Some(name) = &method.get {
                if !names.contains(name) {
                    names.push(name.clone());
                }
            }
            if let Some(name) = &method.set {
                if !names.contains(name) {
                    names.push(name.clone());
                }
            }
        }
        names
    };
    let type_name = quote!(#self_ty).to_string().replace(' ', "");

    let expanded = quote! {
        #input

        impl axon_controller::Server for #self_ty {
            fn name(&self) -> &'static str { #type_name }

            fn methods(&self) -> Vec<&'static str> {
                vec![#(#method_names),*]
            }

            fn props(&self) -> Vec<&'static str> {
                vec![#(#props),*]
            }

            fn call(
                &mut self,
                method: &str,
                args: &[serde_json::Value],
                kwargs: &serde_json::Map<String, serde_json::Value>,
            ) -> Result<serde_json::Value, axon_controller::InvokeError> {
                match method {
                    #(#call_arms)*
                    _ => Err(axon_controller::protocol_error("method_not_found", method)),
                }
            }

            fn get(&self, name: &str) -> Result<serde_json::Value, axon_controller::InvokeError> {
                match name {
                    #(#get_arms)*
                    _ => Err(axon_controller::protocol_error("property_not_found", name)),
                }
            }

            fn set(
                &mut self,
                name: &str,
                value: &serde_json::Value,
            ) -> Result<serde_json::Value, axon_controller::InvokeError> {
                match name {
                    #(#set_arms)*
                    _ => Err(axon_controller::protocol_error("property_not_found", name)),
                }
            }
        }
    };
    expanded.into()
}
